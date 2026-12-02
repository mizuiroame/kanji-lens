"""Export manga-ocr's 2-layer text decoder as two ONNX graphs with an explicit KV cache:
decoder_cross.onnx: encoder_hidden (B, 197, 768) -> the image's keys and values for both layers
decoder_step.onnx: one token per beam, its position, those keys/values and the cache -> log-probs, new cache
Only to make the files of the `reader-1` release; the app needs only onnxruntime.

Usage (needs torch, any recent version):
    python scripts/export_reader.py <folder of kha-white/manga-ocr-base with pytorch_model.bin> <output folder>
The image encoder is onnx-community/manga-ocr-base-ONNX's onnx/encoder_model.onnx (fp32); vocab.txt is the model's.
The decoder is written out here, not traced from transformers: its 2 BERT layers with cross-attention, so that the
cache is plain tensors and each step is one cheap call."""
import sys

import torch
import torch.nn.functional as F

SNAPSHOT, OUT = sys.argv[1], sys.argv[2]
HEADS, LAYERS, EPS = 12, 2, 1e-12
sd = torch.load(f"{SNAPSHOT}/pytorch_model.bin", map_location="cpu", weights_only=True)


def W(name):
    return torch.nn.Parameter(sd["decoder." + name].float(), requires_grad=False)


def split(x):  # (B, L, 768) -> (B, 12, L, 64)
    b, n, _ = x.shape
    return x.view(b, n, HEADS, 64).transpose(1, 2)


def merge(x):
    b, _, n, _ = x.shape
    return x.transpose(1, 2).reshape(b, n, HEADS * 64)


class Cross(torch.nn.Module):
    def __init__(self):
        super().__init__()
        for i in range(LAYERS):
            p = f"bert.encoder.layer.{i}.crossattention.self."
            for part in ("key", "value"):
                setattr(self, f"w{i}{part}", W(p + part + ".weight"))
                setattr(self, f"b{i}{part}", W(p + part + ".bias"))

    def forward(self, hidden):
        out = []
        for i in range(LAYERS):
            for part in ("key", "value"):
                out.append(split(F.linear(hidden, getattr(self, f"w{i}{part}"), getattr(self, f"b{i}{part}"))))
        return tuple(out)  # k0, v0, k1, v1


class Step(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.params = torch.nn.ParameterDict({k[len("decoder."):].replace(".", "__"): W(k[len("decoder."):])
                                               for k in sd if k.startswith("decoder.") and not k.endswith("position_ids")})

    def p(self, name):
        return self.params[name.replace(".", "__")]

    def lin(self, x, name):
        return F.linear(x, self.p(name + ".weight"), self.p(name + ".bias"))

    def norm(self, x, name):
        return F.layer_norm(x, (768,), self.p(name + ".weight"), self.p(name + ".bias"), EPS)

    def attend(self, q, k, v):
        weights = torch.softmax(q @ k.transpose(-1, -2) / 8.0, dim=-1)
        return merge(weights @ v)

    def forward(self, token, position, ck0, cv0, ck1, cv1, pk0, pv0, pk1, pv1):
        e = "bert.embeddings."
        x = (self.p(e + "word_embeddings.weight")[token] + self.p(e + "position_embeddings.weight")[position]
             + self.p(e + "token_type_embeddings.weight")[0])[:, None, :]
        x = self.norm(x, e + "LayerNorm")
        cross, past, present = ((ck0, cv0), (ck1, cv1)), ((pk0, pv0), (pk1, pv1)), []
        for i in range(LAYERS):
            pre = f"bert.encoder.layer.{i}."
            a = pre + "attention."
            q = split(self.lin(x, a + "self.query"))
            k = torch.cat([past[i][0], split(self.lin(x, a + "self.key"))], dim=2)
            v = torch.cat([past[i][1], split(self.lin(x, a + "self.value"))], dim=2)
            present += [k, v]
            x = self.norm(self.lin(self.attend(q, k, v), a + "output.dense") + x, a + "output.LayerNorm")
            c = pre + "crossattention."
            q = split(self.lin(x, c + "self.query"))
            x = self.norm(self.lin(self.attend(q, *cross[i]), c + "output.dense") + x, c + "output.LayerNorm")
            f = self.lin(F.gelu(self.lin(x, pre + "intermediate.dense")), pre + "output.dense")
            x = self.norm(f + x, pre + "output.LayerNorm")
        t = "cls.predictions."
        y = self.norm(F.gelu(self.lin(x, t + "transform.dense")), t + "transform.LayerNorm")
        logits = F.linear(y[:, 0, :], self.p(e + "word_embeddings.weight"), self.p(t + "bias"))
        return (torch.log_softmax(logits, dim=-1), *present)


B = 4
hidden = torch.randn(B, 197, 768)
torch.onnx.export(Cross(), (hidden,), f"{OUT}/decoder_cross.onnx", input_names=["encoder_hidden"],
                  output_names=["ck0", "cv0", "ck1", "cv1"], dynamic_axes={"encoder_hidden": {0: "beams"},
                  **{n: {0: "beams"} for n in ("ck0", "cv0", "ck1", "cv1")}}, opset_version=17, dynamo=False)
cross = Cross()(hidden)
past = [torch.zeros(B, HEADS, 0, 64) for _ in range(4)]
names_past, names_present = ["pk0", "pv0", "pk1", "pv1"], ["k0", "v0", "k1", "v1"]
torch.onnx.export(
    Step(), (torch.tensor([2] * B), torch.tensor(0), *cross, *past), f"{OUT}/decoder_step.onnx",
    input_names=["token", "position", "ck0", "cv0", "ck1", "cv1", *names_past],
    output_names=["log_probs", *names_present],
    dynamic_axes={"token": {0: "beams"}, "log_probs": {0: "beams"},
                  **{n: {0: "beams"} for n in ("ck0", "cv0", "ck1", "cv1")},
                  **{n: {0: "beams", 2: "past"} for n in names_past},
                  **{n: {0: "beams", 2: "length"} for n in names_present}},
    opset_version=17, dynamo=False)
print("exported")
