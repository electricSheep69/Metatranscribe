# Recording setup (OBS)

Transcription quality is decided at capture time. Whisper cannot recover what
the microphone never picked up, and poor audio is the root cause of most
hallucinated output.

## Settings that matter

Since only the audio is used, keep video lightweight and spend bitrate on audio.

**Settings → Output → Recording**

| Setting | Suggested | Why |
|---|---|---|
| Recording format | `mkv` | Survives a crash mid-recording; `mp4` can be left unplayable. |
| Video bitrate | 800–1500 Kbps | The video is discarded. |
| Audio bitrate | 160 Kbps | Keep audio clean. |
| Encoder | Apple VT H264 Hardware | Offloads encoding to the media engine. |

**Settings → Audio**

Sample rate `48 kHz`. Metatranscribe downsamples to `16 kHz` mono WAV and
optionally applies a high-pass filter + `loudnorm` during preprocessing.

## Capturing both sides of the call

Add both desktop audio (other participants) and your microphone source so the
transcript includes everyone. Check input levels before important calls.

## File size

- Set `trash_source = true` in `~/.config/metatranscribe/config.toml` (or pass
  `--trash-source`) to move recordings to Trash safely after transcription.
  Collisions in `~/.Trash` are automatically renamed with a timestamp.
- Or keep the recordings if you want archival audio.

## Audio-only alternative

[BlackHole](https://github.com/ExistentialAudio/BlackHole) lets QuickTime record
system audio without video:

```bash
brew install blackhole-2ch
```

In **Audio MIDI Setup**, create a Multi-Output Device (speakers + BlackHole)
and an Aggregate Device (BlackHole + microphone).

## Consent

Recording participants may require their knowledge or consent depending on your
jurisdiction and institution's policy.
