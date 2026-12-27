# Running the watcher automatically

`metatranscribe watch` runs in the foreground until stopped with Ctrl-C. To keep
it running in the background from login, install the included `launchd` agent.

## Install

1. Ensure the log directory exists:

```bash
mkdir -p ~/Library/Logs/metatranscribe
```

2. Install the plist template with your paths (replace `__BIN__` with the full
   path returned by `command -v metatranscribe`):

```bash
sed "s|__HOME__|$HOME|g; s|__BIN__|$(command -v metatranscribe)|g" \
  launchd/com.metatranscribe.watch.plist \
  > ~/Library/LaunchAgents/com.metatranscribe.watch.plist
```

3. Load the agent:

```bash
launchctl load ~/Library/LaunchAgents/com.metatranscribe.watch.plist
```

## Check status and logs

```bash
launchctl list | grep metatranscribe
tail -f ~/Library/Logs/metatranscribe/watch.log ~/Library/Logs/metatranscribe/watch.err
```

## Stop or uninstall

```bash
launchctl unload ~/Library/LaunchAgents/com.metatranscribe.watch.plist
```

## Permissions

If macOS blocks access to `~/Movies` or `~/Documents`, grant **Full Disk Access**
to the `metatranscribe` binary (or Python interpreter in the venv) under
**System Settings → Privacy & Security → Full Disk Access**.
