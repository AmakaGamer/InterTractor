Synthetic fixture for the correction-script `all` run (D-018). Images are flat generated PNGs, not photos.
Regenerate with `python tests/fixtures/make_testset_images.py`.

Label rules (see `rodi/scoring.py`):
- Delimiter `,` `;` or tab is detected; header names are case-insensitive; numbers may use a decimal comma;
  UTF-8 or Windows-1252. Missing required column (L1/L2 `id`; L3 `tyre_id,zone,depth_mm`) -> `labels_error`.
- Ids match elements ignoring case, path and image/video extension. If most labels match nothing, `id_hint` says so.
- L1/L2: a blank size/DOT cell is NOT scored; DOT predictions where the label is blank are only counted in
  `n_unlabelled_predictions`. For `markings`, a blank cell in an existing column means "none expected" (any
  predicted marking is wrong). Refused (unmeasurable/error) elements count as wrong and are listed in `refused`.
- L3: zones `inner|centre|outer` (aliases center/middle/mid, in/int/interior, out/ext/exterior); gauge depth must be
  finite in 0..30 mm, other rows are skipped and counted in `n_label_rows_skipped`. Missing zones lower `coverage`.
- L5: a malformed `<id>.txt` is skipped (`labels_errors`); a txt without a video counts all its items as missed.
- L3 `RL/` holds one photo per groove named by zone (`inner|centre|outer.png`, D-043); `FL/` and `FR/` are untagged.
