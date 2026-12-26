// SPDX-License-Identifier: MIT
// Exercise packaged WASM against a deterministic host. No device or audio I/O.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const domains = {
    aster_sys_call: [1, 3, 4, 6, 12],
    aster_storage_call: [8],
    aster_hw_call: [7, 15],
    aster_gfx_call: [9, 10, 14],
    aster_media_call: [2, 5],
    aster_net_call: [11, 13],
};

function run(name, injectBadCount = false) {
    const id = "aster.svc." + name;
    const pkg = fs.readFileSync(path.join(__dirname, "../../build/services/dist/riscv", id + ".ast"));
    const section = (p) => {
        const off = pkg.readUInt32LE(p);
        return pkg.subarray(off, off + pkg.readUInt32LE(p + 4));
    };
    const manifest = JSON.parse(section(12));
    assert.equal(manifest.id, id);
    if (name === "core") assert.equal(manifest.memory.max, manifest.memory.initial);
    else assert.ok(manifest.memory.max > manifest.memory.initial);
    const logs = [];
    let exited, calls = 0, handle = 0, opens = 0, busy = false;
    let accepted = 0, consumed = 0, state = 0, frameBytes = 0;
    const contention = new Set([1024, 1536]);
    const wrongDomains = new Set();

    function invoke(domain, route, h, io, il, oo, ol) {
        const sid = route >>> 16, op = route & 255;
        if (!domains[domain].includes(sid)) {
            wrongDomains.add(domain);
            return -3;
        }
        if (((route >>> 8) & 255) !== 1) return -13;
        // Start near UINT32_MAX to check unsigned elapsed-time arithmetic.
        if (sid === 1 && op === 2) return (h || io || il || oo || ol) ? -1 : ++calls - 100;
        io >>>= 0;
        oo >>>= 0;
        const valid = (o, n) => n ? o && n > 0 && o + n <= memory.length : !o;
        if (!valid(io, il) || !valid(oo, ol) || (io < oo + ol && oo < io + il)) return -1;
        const read = () => Array.from(new Uint32Array(memory.buffer, io, il / 4));
        const reply = (...values) => {
            assert.equal(ol, values.length * 4);
            new Uint32Array(memory.buffer, oo, values.length).set(values);
            return 0;
        };
        if (sid === 1) {
            assert.equal(h, 0);
            switch (op) {
            case 1: {
                if (il !== 12 || ol !== 16) return -1;
                const [service, major, minor] = read();
                if (service !== 1 && service !== 2) return -3;
                if (major !== 1 || minor > 0) return -13;
                return service === 1 ? reply(1, 0, 30, 256) : reply(1, 0, 62, 4096);
            }
            case 3:
                assert.ok(il > 0 && il <= 256 && !ol);
                assert.equal(memory[io + il - 1], 10, "expected newline after probe log");
                logs.push(memory.toString("utf8", io, io + il - 1));
                return 0;
            case 4:
                assert.ok(il === 4 && !ol);
                exited = memory.readInt32LE(io);
                return 0;
            }
        }
        assert.equal(sid, 2);
        if (!manifest.permissions?.includes("pcm")) return -4;
        if (op === 1) {
            assert.equal(h, 0);
            if (busy) {
                busy = false;
                return -5;
            }
            const stereo = name === "stereo";
            assert.deepEqual(read(), [stereo ? 44100 : 16000, stereo ? 2 : 1, 2048, 2048]);
            frameBytes = stereo ? 4 : 2;
            accepted = consumed = 0;
            state = 1;
            handle = ++opens;
            return reply(handle);
        }
        if (!handle || h !== handle) return -10;
        const queued = accepted - consumed;
        switch (op) {
        case 2: {
            if (!il || il > 4096 || il % frameBytes || ol) return -1;
            assert.ok(memory.subarray(io, io + il).every(b => b === 0));
            if (contention.delete(accepted)) return -15;
            const n = Math.min(2048 - queued, il / frameBytes);
            if (!n) return -15;
            accepted += n;
            if (accepted === 2048) state = 2;
            return n * frameBytes;
        }
        case 3:
            return reply(state, 2048, queued, accepted,
                         consumed - Number(injectBadCount && state === 4), 0, 48000, 0);
        case 4:
            assert.equal(accepted, name === "stereo" ? 22050 : 8000);
            state = 3;
            return 0;
        case 5:
            handle = 0;
            busy = true;
            return 0;
        default:
            assert.fail("unknown operation");
        }
    }

    const mod = new WebAssembly.Module(section(20));
    const env = Object.fromEntries(Object.keys(domains).map(key => [key, invoke.bind(null, key)]));
    const {exports: app} = new WebAssembly.Instance(mod, {env});
    const memory = Buffer.from(app.memory.buffer);
    const event = app.__heap_base.value;
    const tick = () => app.aster_app_event(event);
    assert.equal(app.aster_app_init(), 0);
    app.aster_app_start();
    memory.writeUInt32LE(1, event + 8); // ASTER_EVENT_FRAME
    if (name === "spin" || name === "trap") {
        const error = name === "spin" ? {code: "ERR_SCRIPT_EXECUTION_TIMEOUT"} : /unreachable/;
        assert.throws(() => vm.runInNewContext("tick()", {tick}, {timeout: 250}), error);
        assert.deepEqual(logs, ["svc " + name + " ARMED"]);
        assert.ok(handle && state === 2 && exited === undefined);
        return;
    }
    for (let i = 0; i < 250 && exited === undefined; ++i) {
        if (state === 2 || state === 3) consumed = Math.min(consumed + 512, accepted);
        if (state === 3 && accepted === consumed) state = 4;
        tick();
    }
    app.aster_app_stop();
    assert.equal(exited, injectBadCount ? -7 : 0, logs.join("\n"));
    assert.equal(handle, 0);
    if (injectBadCount) {
        assert.match(logs.at(-1), /FAIL .*got=7999 want=8000/);
        return;
    }
    assert.equal(logs.at(-1), "svc " + name + " PASS");
    if (name === "core") {
        assert.equal(calls, (4096 + 1) * 5);
        assert.deepEqual(wrongDomains, new Set(Object.keys(domains)));
        for (let round = 1; round <= 5; ++round) {
            assert.equal(logs[round], "svc core bench round=" + round + " calls=4096 ms=4096");
        }
    }
    if (name === "mono" || name === "stereo") {
        assert.equal(opens, 2);
        assert.equal(contention.size, 0);
    }
}

for (const name of ["core", "mono", "stereo", "deny", "spin", "trap"]) {
    run(name);
    console.log("WASM probe OK", name);
}
run("mono", true);
console.log("WASM probe detected injected drain count mismatch");
