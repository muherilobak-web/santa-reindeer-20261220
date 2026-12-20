# One Image: Santa's Reindeer Caught Napping on the Job

A single procedural picture-book scene: Santa's red-nosed reindeer has
fallen fast asleep in the snow mid-shift — harness half on, bell collar
neat but one strap slipped diagonally and dangling unbuckled, the trace
strap trailing undone across the snow well short of the sleigh, the rein
unclipped and pooled slack in the snow — while the loaded sleigh waits
beside it under a crescent moon, lantern lit, Santa's hat dropped in the
snow. A dream bubble with a carrot floats
above the reindeer, one hind leg still kicking gently in its sleep.

## Run

```sh
python3 main.py
```

This writes a 1024×1024 PNG to `/output/entry.png` (falling back to
`./entry.png` only if `/output` is not writable).

## How it works

Standard library only — no Pillow, no numpy, no assets, no network, no
input. Every shape is rasterised by a small scanline renderer in
`main.py` (polygons, ellipses, Bézier curves, thick polylines, radial
glows) at 2× supersampling for smooth edges, then downsampled and
encoded as a PNG with `zlib` + `struct`. The output is deterministic:
the same bytes on every run, well under the size and time limits.

## License

MIT — see [LICENSE](LICENSE).
