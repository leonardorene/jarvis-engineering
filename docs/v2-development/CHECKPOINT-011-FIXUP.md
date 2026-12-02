# Integrated CI correction
Run 46787729380 failed in two cases at the canonical mission digest binding. Use the existing `sha256:`-prefixed mission digest in all v2 contracts; raw artifact and claim digests remain raw hex. Do not change the legacy canonical digest. The demo also explicitly exercises missing-quality rejection before accepting the verified fixture. CI pending.
