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
