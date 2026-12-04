"""Why is the microphone silent? Windows can mute a microphone or set its level to 0, and then every
recording is pure silence (peak exactly 0). Asked only after a silent recording, never otherwise."""

import logging

log = logging.getLogger(__name__)


def silence_reason(device_name: str | None) -> str | None:
    """A short message when the microphone is muted or turned down in Windows, else None."""
    try:
        from comtypes import CLSCTX_ALL
        from pycaw.api.endpointvolume import IAudioEndpointVolume
        from pycaw.constants import DEVICE_STATE, EDataFlow
        from pycaw.pycaw import AudioUtilities
        endpoints = AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(
            EDataFlow.eCapture.value, DEVICE_STATE.ACTIVE.value)
        wanted = (device_name or "").lower()
        for i in range(endpoints.GetCount()):
            dev = endpoints.Item(i)
            name = AudioUtilities.CreateDevice(dev).FriendlyName or ""
            if wanted and wanted not in name.lower() and name.lower() not in wanted:
                continue
            volume = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None).QueryInterface(IAudioEndpointVolume)
            if volume.GetMute():
                return "Your microphone is muted in Windows"
            if volume.GetMasterVolumeLevelScalar() < 0.02:
                return "Your microphone volume is 0 in Windows"
    except Exception:
        log.debug("could not read the microphone state", exc_info=True)
    return None
