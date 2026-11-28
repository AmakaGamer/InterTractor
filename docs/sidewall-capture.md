# Sidewall photo capture protocol (L1/L2 calibration set)

Goal: a labelled set of our own sidewall photos to measure L2 accuracy and calibrate confidence
(`python eval/l1l2_eval.py`). Photos and `labels.csv` live in `data/own/sidewall/` (gitignored; never commit them,
never paste them into docs or tests). Two people, about 40 min.

## How many
- **At least 15 distinct tyres (target 25)**: mix sizes, brands, ages and wear in the room.
- Per tyre, 3 shots: **size** line (e.g. `205/55 R16 91V`), **DOT** date oval (4 digits after `DOT`), and one **both**
  wide shot at 30-40 cm. About 70 photos in total.
- 8 tyres: add a torch at a grazing angle (~15 degrees, `torch_grazing`) and one `far` shot (~80 cm).
- 5 tyres: one deliberately bad shot (30 degree angle, dirty/wet, partially cropped). These test `unmeasurable`.
- The DOT is on **one side only**: photograph both sides, note which one carries the date oval (`sidewall_side`).

## How to shoot
- Phone in landscape, native camera app, no digital zoom, HDR off. Tap to focus on the embossed text.
- 20-40 cm for size/DOT shots. Keep the text roughly horizontal in the frame: rotate the phone, not the tyre.
- Wipe the rubber first. Avoid the flash glare spot (move 20 cm or use shade). Embossed black-on-black text is
  best seen with raking light from the side.
- Keep the original JPEG/HEIC. No WhatsApp or other re-compression.

## File naming (compatible with D-010 and `--group dir`)
Either one folder per tyre (`t07/size.jpg`, `t07/dot.jpg`, `t07/both.jpg`) or flat files `<tyre_id>_<shot>_<n>.jpg`
(`t07_size_1.jpg`). `tyre_id` is the same for every photo of one physical tyre. `labels.csv` has one row per photo and
`file` is the path relative to the folder holding `labels.csv`.

## Labelling `labels.csv` (UTF-8)
Start from a generated skeleton: `python eval/l1l2_labels_template.py data/own/sidewall` writes `labels.csv` with
`file`, `tyre_id`, `shot`, `split` (every third tyre `held`) and distance/light hints from the file names
(`size`, `dot`, `both`, `wide`, `torch`, `far`, `bad`); every label cell is left blank for you. It never
overwrites an existing `labels.csv` (use `--force`).

Read the label **from the physical tyre while touching the embossing**, never from the model output.

Columns: `file,tyre_id,split,shot,size_text,vehicle_class,width_mm,aspect_ratio,construction,rim_in,load_index,`
`load_index_dual,speed_symbol,markings,dot_text,dot_week,dot_year,light,distance,sidewall_side,device,notes`

- Blank cell = **not visible in this photo** (expected null; a prediction there counts as hallucination).
  `-` = visible but I cannot decode it.
- `size_text` / `dot_text`: verbatim as embossed (oracle for the character error rate).
- `markings`: pipe-separated normalised values, e.g. `XL|M+S` (values of `TyreMarking`).
- `shot` in `size|dot|both|wide`; `light` in `daylight|indoor|flash|torch_grazing`; `distance` in `near|mid|far`.
- `split` in `dev|held`, assigned **per tyre** (about 2/3 dev, 1/3 held), never per photo. Use `held` once, at the end.
  A tyre that appears in both splits is rejected by the harness.

After labelling, compare read strategies on the dev split, e.g.
`python eval/l1l2_eval.py --labels data/own/sidewall/labels.csv --split dev --variant overview_tiles --out docs/experiments/l2.md`
(variants: `baseline`, `overview`, `overview_tiles`, `no_tiebreak`, `verify_always`).

Check before running anything: `python eval/l1l2_eval.py --labels data/own/sidewall/labels.csv --dry-run`
(validates columns/values, lists missing files, makes no model calls).
