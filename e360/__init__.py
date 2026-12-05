"""Energy360 findings engine: tolerant Excel reader, waste segmentation and cause classifier.

The baseline (what the building should have used) comes from detector_v2's leak-free
12-fold OOF Huber model; this package turns its residuals into official findings.
See handoff.md for why the pieces were combined this way.
"""
