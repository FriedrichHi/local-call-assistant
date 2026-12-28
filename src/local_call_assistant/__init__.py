import os

# ONNX Runtime, which finds speech and names, sends usage data to Microsoft unless this is set
# before it starts. So it stands here, before anything is loaded. A value of your own is kept.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")

from local_call_assistant.domain import RecordingState, can_transition  # noqa: E402
from local_call_assistant.models import Manifest  # noqa: E402

__all__ = ["Manifest", "RecordingState", "can_transition"]
