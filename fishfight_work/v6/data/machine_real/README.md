# Real-machine acceptance images

Source: Google Drive folder `08_anh_may_that`, ID `15uv1dNzYn8JnIXXtd97sv94Aq0ZYbbYD`.

- `MAY_THAT_2026-12-30_1920x1200.png`: original 1920×1200 Windows 11/Roblox windowed screenshot.
- `MAY_THAT_crop_thanh.png`: crop around the meter, supplied with the source set.
- `MAY_THAT_gt.json`: supplied pixel ground truth; `zone_flags[0]="est"` because the needle occludes the upper green-zone edge.
- `GHI_CHU.md`: supplied measurements and limitations.

These are additional acceptance images, not a replacement for the locked benchmark. One frame does not establish latency, frame rate, hit rate, Windows runtime behavior, or a ceiling. Occluded/estimated edges must be evaluated with the supplied occlusion flag rather than reported as an unjustified mismatch.
