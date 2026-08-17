# Recording setup (OBS)

The pipeline works with any recording, but transcription quality is decided at
capture time. Whisper cannot recover what the microphone never picked up, and
poor audio is the root cause of most hallucinated output.

## Why record locally at all

Google Meet's built-in recording requires Business Standard or above. On
Workspace Starter (and on personal accounts) it is unavailable, so local capture
via OBS is the practical route.

## Settings that matter

Since only the audio is ever used, video quality is irrelevant — turn it down
and save disk, CPU, and battery during the call.

**Settings → Output → Recording**

| Setting | Suggested | Why |
|---|---|---|
| Recording format | `mkv` | Survives a crash mid-recording; `mp4` can be left unplayable. |
| Video bitrate | 800–1500 Kbps | The video is discarded. Anything higher is waste. |
| Audio bitrate | 160 Kbps | This is the part that matters. Do not economise here. |
| Encoder | Apple VT H264 Hardware | Offloads to the media engine instead of the CPU. |

**Settings → Video**

Drop output (scaled) resolution to something like 960×540 or 640×360.

**Settings → Audio**

Sample rate 48 kHz. Whisper resamples to 16 kHz internally, so higher is
pointless, but lower loses detail.

## Capturing both sides of the call

OBS captures desktop audio (the other participants) natively on macOS via its
audio capture source. Your own voice comes from the microphone source — add both
so the transcript includes everyone, not just the other side.

Check the levels of both sources before an important meeting. A common failure
is your own microphone sitting 20 dB below everyone else, which Whisper then
transcribes as silence or garbage.

## Note on file size

An hour of even low-bitrate video is far larger than the audio alone. Options:

- Set `TRASH_SOURCE_AFTER=true` in the config to move recordings to Trash once
  transcribed (Trash, not deletion — a bad transcript is recoverable).
- Or keep the recordings; disk is cheap and audio you cannot re-record is not.

## Audio-only alternative

If you would rather not encode video at all, [BlackHole](https://github.com/ExistentialAudio/BlackHole)
is a free virtual audio driver that lets QuickTime record system audio:

```bash
brew install blackhole-2ch
```

Then in **Audio MIDI Setup**, create a Multi-Output Device (your speakers +
BlackHole) so you still hear the call, and an Aggregate Device (BlackHole + your
microphone) so both sides are captured. Record from that in QuickTime.

This produces much smaller files and lighter CPU load, at the cost of a fiddly
one-time setup. If OBS is already configured and working, there is no strong
reason to switch.

## Consent

Recording participants may require their knowledge or consent depending on your
jurisdiction and your institution's policy. Unlike Meet's built-in recording,
local capture gives no on-screen indicator to other participants. Handle that
honestly.
