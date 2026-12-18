// The browser gets the app's secret key through native messaging (as the installed app sets
// up). For the tests: a host that only answers {"want": "key"} with the key the app made in
// CFG, and never starts the app (the tests start and stop it themselves).
const fs = require("fs");
const path = require("path");

const ID = "iomfaojagjphjdphkipgejgebijmpfph";

function registerKeyHost(work, cfg, py) {
  const hostDir = path.join(work, "profile", "NativeMessagingHosts");
  fs.mkdirSync(hostDir, { recursive: true });
  const code = path.join(work, "key-host.py");
  fs.writeFileSync(code, [
    "import json, struct, sys",
    "head = sys.stdin.buffer.read(4)",
    "msg = json.loads(sys.stdin.buffer.read(struct.unpack('<I', head)[0])) if len(head) == 4 else {}",
    "if msg.get('want') == 'key':",
    `    key = open(${JSON.stringify(path.join(cfg, "FlowDownloads", "bridge.key"))}).read().strip()`,
    "    data = json.dumps({'key': key}).encode()",
    "    sys.stdout.buffer.write(struct.pack('<I', len(data)) + data)",
    "    sys.stdout.buffer.flush()",
    "",
  ].join("\n"));
  const script = path.join(work, "native-host.sh");
  fs.writeFileSync(script, `#!/bin/sh\nexec "${py}" -I "${code}"\n`, { mode: 0o755 });
  const manifest = path.join(hostDir, "com.flowdownloads.app.json");
  fs.writeFileSync(manifest, JSON.stringify({
    name: "com.flowdownloads.app", description: "Flow Downloads (teste)", path: script, type: "stdio",
    allowed_origins: [`chrome-extension://${ID}/`] }));
  return { manifest, script };
}

module.exports = { registerKeyHost };
