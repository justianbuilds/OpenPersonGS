// Pack a PLY/Splat file into a quantized KSplat stream for single-file offline preview (source master stays untouched).
import fs from 'node:fs';
import {PlyLoader, SplatLoader} from './node_modules/@mkkellogg/gaussian-splats-3d/build/gaussian-splats-3d.module.js';
globalThis.window = globalThis;
const [path, sh, threshold, compression] = process.argv.slice(2);
const bytes = fs.readFileSync(path);
const input = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
const buf = path.toLowerCase().endsWith('.ply')
  ? await PlyLoader.loadFromFileData(input, +threshold, +compression, true, +sh)
  : await SplatLoader.loadFromFileData(input, +threshold, +compression, true);
if (!buf.getSplatCount()) throw new Error('No visible Gaussian splats after packing');
process.stdout.write(Buffer.from(buf.bufferData));
console.error(buf.getSplatCount());
