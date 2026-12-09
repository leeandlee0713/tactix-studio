"""Regular TV broadcast (90-minute) analysis: shot classification, overlay masks, smoothed homographies,
camera field of view, off-screen player imputation and chunked JSON output (tactix.broadcast/1).

Every player position written here carries ``status`` ("observed" | "inferred") and ``confidence`` so the
UI never mixes what the camera saw with what was inferred.
"""
