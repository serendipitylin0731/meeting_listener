const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { extractFile } = require("@electron/asar");

const archive = process.argv[2];
const manifest = JSON.parse(extractFile(archive, "package.json"));
assert.equal(manifest.version, require("./package.json").version, "Unexpected packaged version");
const expectedIcon = readFileSync(join(__dirname, "assets", "icon.png"));
assert.ok(extractFile(archive, join("assets", "icon.png")).equals(expectedIcon), "Unexpected packaged icon");
