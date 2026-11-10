"""Shared transport limits for bounded latest-frame video delivery."""

MAX_CAPTURE_FPS = 30
MIN_FRAME_WIDTH = 320
MAX_FRAME_DIMENSION = 2560
# Base64 plus a 256 KiB scene result fits the existing 1536 KiB image reply
# and 2 MiB RPC message limits. Keep this bound synchronized with consumers.
MAX_FRAME_BYTES = 768 * 1024
