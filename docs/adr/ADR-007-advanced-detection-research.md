# ADR-007 — Keep the tested model-based detection arms experimental

Status: decision for the measured M09 detection, mask and OCR configurations.

Keep M02 and the default CPU processing path. Run Grounding DINO Tiny, SAM ViT-B and Tesseract only through the separate M09 synthetic benchmark environment. Their dependencies and model files stay outside the runtime lock and are unnecessary for the CLI and editor. Fetching pinned public artifacts is separate from inference, which loads local files with every SHA-256 verified.

On the 36-page transfer corpus, Grounding DINO recovered 70 of 72 annotated hard logos, and DINO with SAM recovered 71. The two arms nevertheless produced seven proposals on the six blank controls. The exploratory gate also counts new splits and merges per page, so an improvement on one page cannot offset a new error elsewhere. SAM masks significantly improve on box-shaped masks for already matched DINO proposals. Their prompts still inherit detector false positives. Standalone OCR grouping caused no changes to confirmed detections. On the conditional controls, the same observed pixels supported a real tagline or an unrelated caption, depending on annotation intent.

The measured machine ran on CPU only. The model downloads total 1,064,338,576 bytes before processor files. The benchmark records per-stage wall time and CPU cost, along with process memory. Advisory checks of the separate research requirements identified findings in setuptools, PyTorch and Transformers. Secure distribution and any future activation require a new evaluation of the exact runtime and package terms.

Evidence and reproduction commands are in the [benchmark guide](../difficult-layouts.md#cpu-model-and-ocr-comparison). The [source inventory](../m09-model-sources.md) covers licenses, checkpoints and the training-data distinction. This decision covers the measured detector, mask and OCR arms. Differentiable reconstruction has its own experiment under AI-03.
