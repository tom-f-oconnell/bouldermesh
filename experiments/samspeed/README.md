# SAM 3D Body off a CUDA GPU

Whether a body job could run SAM 3D Body on a CPU (or a Mac's GPU), which `body.sam_device()` refuses.
`time_sam.py` loads it as a body job does and times frames; its docstring says how to run it, in the image or on a Mac.

Dec 9, 2026, on hal (Threadripper 3960X, RTX 3090, both busy with other work), image 14dff1a, SAM's sample picture:

| device | a frame, body decoder | with the hand decoder |
|---|---|---|
| RTX 3090 | 0.76 s (median of 7) | 3.35 s (median of 7) |
| CPU, 8 threads | 82 s (median of 5: 72 to 99) | 270 s (1 frame) |

A go has about 150 frames, so about 2 minutes of SAM on the GPU and 3.4 hours on 8 CPU threads.

SAM's code (b5c765a) also can't run off CUDA as it is: its estimator and model move each frame "to cuda" in eight
places, whatever device the model is on. The script times a copy with those changed (`ANYWHERE`). A Mac's GPU (MPS)
needs the same changes, and hasn't been tried.

**Later the same day: the CPU's 82 s was the model's own bfloat16, which a CPU only emulates.** With its backbone in
float32 (`--dtype float32`), the same 8 threads took 5.0 s a frame (13.8 s with the hand decoder), and put the sample's
joints a median 1.6 mm (2.4 mm at most) from the GPU's: about 12 minutes of SAM a go, not hours. `body.Sam` now loads
SAM that way off CUDA itself (a changed copy of its code, `body.anywhere()`), and on a Mac's GPU tries float16, then
float32, then the CPU, holding each to the GPU's joints for the sample (`backend/samcheck.json`).

Not measured: more CPU threads, an Apple Silicon CPU, MPS.

**First real Mac (taytay, Apple Silicon, 18 GB), Dec 9, 2026.** SAM failed on its GPU (MPS): MHR, the body model,
multiplies by sparse matrices, which MPS has no kernels for. It fell back to its CPU in float32: 2.5 s a frame
(8.0 s with the hand decoder), and the body job (a go of 174 frames, mesh 1a58d42cc244) took 33 min, where GPU
machines took 8 to 13 min for that mesh's earlier ones.

Its SAM results for those 174 frames against hal's RTX 3090 on the same frames, boxes and focal lengths
(`gpu_same.py`-style run, not kept): SAM found a body in the same 174 frames; its joints in the picture a median
0.4 px apart (1.5 px at most); in 3D, less the hips, a median 4.7 mm a frame (15 mm at most). The 3090 with its
backbone in float32 rather than bfloat16 was as far from the Mac (4.6 mm), so the gap is the CPU's arithmetic, not the
number type. One frame of 174 had SAM's prior kept on one and not the other.

Since then MHR runs on a Mac's CPU beside the rest on its GPU (`body.ANYWHERE`); tried the same way on a CUDA GPU, the
sample's joints were as before and a frame no slower. Not yet tried on a Mac's GPU.

Dec 10, 2026, on hal's 3090 while two machines' jobs shared it: SAM spent most of a frame waiting for the GPU, not
using it (0.14 s of its kernels a frame against 1.2 s, and 0.44 s against 4.8 s with its hand decoder). Indexing with
masks, Python lists and tensors made on the CPU made it wait for all queued work about 540 times a frame (2,300 with
hands), each ~2 ms on a shared GPU; torch.profiler, with record_function round SAM's parts, said where. `body.QUICKER`
(and `quicker()`, `unitquat_to_euler()`) take most of them out, on every device: 0.5 s a frame and 1.9 s with hands,
on 16 full-size frames of a go, whose keypoints and vertices were as near the code's own as two runs of that are to
each other (body ~1e-6 m, with hands ~1e-3 m at most). The CPU copy's sample still matched a CUDA GPU's to 1.6 mm.
