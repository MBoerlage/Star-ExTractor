# ZWO ASI533MM Pro (experimental)

Star ExTractor supports the ASI533MM Pro behind Settings › Equipment (`core/cameras.py`). It is **experimental**
until it has been checked on real 533 frames with a Star'Ex LR: the numbers below come from ZWO's published
material and from one set of sample frames (lights, darks and biases from a 533 user, N.I.N.A.). The sample frames
live in `docs/ASI533MM/` on the developer's disk only (553 MB, not in git); the tests use small crops in
`tests/fixtures/asi533/` with the observatory location and telescope keywords removed.

## Verified facts and their sources

| Fact | Value | Source |
|---|---|---|
| Sensor | Sony IMX533, 3008 × 3008, 3.76 µm pixels, 11.31 × 11.31 mm | ZWO ASI533 Pro series page (zwoastro.com/product/asi533-pro-series/, read 2026-11-27); every sample header (NAXIS1/2, XPIXSZ) |
| ADC | 14-bit | ZWO page; samples: every pixel value of all 32 frames is a multiple of 4 (14-bit × 4 in 16-bit FITS) |
| Full well | 50 ke- (gain 0) | ZWO page and the manual's chart |
| Read noise | 1.0–3.8 e- (chart: 3.82 e- at gain 0, 3.15 at gain 99, 1.50 at gain 100, 1.02 at 460) | ZWO page ("1.0e") and the manual's chart |
| **HCG boundary** | **gain 100**: read noise drops from 3.15 to 1.50 e- there | The chart in ZWO's *ASI533MM/MC Pro manual* (2024-06 edition, listed on zwoastro.com/guides-and-manuals/, fetched 2026-11-27), marked "HCG = 100". Not gain 200 as on the ASI585MM |
| Conversion gain | 3.06 e-/ADU at gain 0, 0.99 at 100, 0.32 at 200 (native 14-bit) | The same chart; the camera driver agrees: N.I.N.A. writes EGAIN = 1.0056 at gain 100 and 0.318 at gain 200 in the samples |
| Dark current | about 0.0005 e-/s/px at −10 °C | The manual's dark-current chart |
| Header keys (N.I.N.A.) | INSTRUME "ZWO ASI533MM Pro", IMAGETYP, GAIN, OFFSET 20, EXPTIME, XPIXSZ 3.76, CCD-TEMP, SET-TEMP, EGAIN, ROWORDER TOP-DOWN; **no EGAINSAV, no RDNOISE** | The samples |

The chart values are read by eye (no table is printed): about ±5 % (±0.05 e- for read noise). They are in
`starextractor/data/asi533mm_pro.csv`, every row marked *published* or *derived*:
`e_per_adu_16bit` = ZWO's e-/ADU ÷ 4 (the ×4 storage). Above gain 300 the chart's e-/ADU is too small to read, so
it is *derived* from ZWO's gain unit (0.1 dB): 0.99 × 10^(−(gain − 100)/200), which matches every readable point
within 3 %. Because the sample frames have no EGAINSAV / RDNOISE, a N.I.N.A. user always gets this table. The
SNR estimate never interpolates across gain 100.

## Measurements on the sample frames

Method: frames read as stored (×4 values in 16-bit ADU, "ADU16"); a 16-pixel border is ignored.

| What | Result | How |
|---|---|---|
| ADU scale | ×4 on all 11 biases, 9 darks and 12 lights | `value % 4 == 0` for every pixel; not ×16 (millions of pixels are not multiples of 16) |
| Bias level, gain 100, offset 20 | 794.9 ADU16 (frame means 794.6–795.4) | mean of each bias |
| Read noise, gain 100 | **5.24 ± 0.06 ADU16** = 1.31 native ADU (5σ-clipped); 6.16 ADU16 unclipped | std of the difference of two biases ÷ √2, five pairs. Clipping removes 0.6 % of the pixels (random telegraph and warm pixels) |
| Read noise in e- | **about 1.3 e-**, *using the published 0.99 e-/ADU*, not measured | 1.31 native ADU × 0.99. It matches the high-conversion-gain value (1.50 e- on the chart), so HCG is on at gain 100 |
| Fixed pattern (master bias) | rows 0.18 ADU16 rms, columns 0.07 ADU16 rms | std of the row and column means of the mean of 11 biases |
| Dark current, gain 100, 20 s | **not measurable**: 0.34 ADU16 in 20 s, which is the size of the bias drift (frame means move by 0.8 ADU16, and the darks are 9 h after the biases at −8.5 to −10.5 °C) | mean dark − mean bias, 5σ-clipped. Upper bound about 0.004 e-/s/px, consistent with ZWO's 0.0005 at −10 °C |
| Hot pixels, 20 s | 0.14 % above 5σ (14.6 ADU16), 0.018 % above 10σ; 234 pixels above 100 ADU16, 26 above 1000, 2 above 10000 (max 13 690) | median of 9 darks − mean bias |
| Conversion gain by photon transfer | **not measured**: no valid data | see below |

**Why the conversion gain could not be measured.** A photon-transfer measurement needs pairs of frames of the
*same* uniform light at the *same* exposure: the difference of a pair removes the fixed pattern and leaves shot and
read noise. The sample lights are a star spectrum that moves by up to 7 rows between frames and changes brightness by
more than a factor 10 (seeing, guiding), so the difference of two lights is dominated by the spectrum moving, not by shot noise.
The darks have almost no signal. The table therefore stays *published*.

### Recipe: measuring the conversion gain properly

1. A dim, uniform light that does not change: an electroluminescent panel or a lamp behind a diffuser over the
   camera (or the Star'Ex's own flat lamp), or a twilight sky through a diffuser. No spectrum, no stars.
2. Gain 100, offset 20, cooled to the usual temperature. Take **two frames at each of five exposures** that fill the
   frame to about 5 %, 15 %, 30 %, 50 % and 70 % of full scale (same exposure within each pair, nothing else
   changed). N.I.N.A. or SharpCap, FITS, no calibration applied.
3. Take **two biases** (shortest exposure) at the same gain and offset.
4. Repeat steps 2 and 3 at **gain 200**.
5. Send them with Help › User Feedback (or a link). For each pair: signal S = mean of the two frames − bias level;
   variance V = (std of the difference)² ÷ 2 − (read noise in ADU)². The slope of S against V is the conversion
   gain in e-/ADU16 (×4 for ZWO's native unit).

## Dispersion on the sample lights (Part 4 of the task, `tests/test_asi533_real.py`)

The 12 lights (gain 200, 8 s, OBJECT "Snapshot", an A-type star) were stacked, straightened and extracted by the
app's own pipeline with the camera set to the ASI533MM Pro and no saved solution:

- Dispersion axis of the stack: **along X**, confident (stripe at row 1773, stripe strength 3500 against 7.6 for
  the other axis); its transpose: along Y, confident.
- Geometry: tilt +0.73°. Extract: rows 1761–1791.
- Blind Balmer search (1.3–1.9 Å/px): **Hγ, Hβ, Hα at 1.571 Å/px**, RMS 0.26 Å; the Wavelength step's free fit
  gives **1.5707 Å/px**, RMS 0.35 Å, from 3 lines. The detector covers about 4107–8833 Å with this grating setting;
  Hδ falls just off the blue edge.
- Check: the same solution puts the telluric O2 B band (6869 Å) and A band (7605 Å) exactly on the two sharp dips in
  the red.
- **The 1.56 Å/px estimate holds** (1.2 Å/px × 3.76 / 2.9 = 1.556; measured +1 %). The search range stays
  1.3–1.9 Å/px: a wide range (1.0–2.5) made this profile ambiguous.
- crop_a 3900–7700 Å and norm_a 5500–5600 Å stay (they are wavelengths): the normalisation band is well inside;
  with this grating setting the blue end of the crop starts about 200 Å before the detector does (Response uses the
  part that exists).

Calibration of the sample set: the darks and biases (gain 100, 20 s) do not match the lights (gain 200, 8 s).
Star ExTractor never applies them silently: Calibration says *"Calibration frames taken at gain 100/offset 20,
lights at 200/20: using dark-bias only"* and uses the dark minus the bias, scaled ×0.4 for the exposure and by the
gain ratio (pedestal match). Without a bias the mismatched dark is refused with an error; a temperature outside
the tolerance is an error too (`tests/test_cameras.py`).

## Open points for real-hardware testing

- The conversion gain at gain 100 and 200 by photon transfer (recipe above); then the table can say *measured*.
- Whether HCG really starts at gain 100 on this camera's firmware (the read noise of the sample biases, 1.3 e-,
  says yes).
- A night with a lamp (neon or argon) frame, to check the dispersion over the whole detector and the curvature.
- A night where the spectrum runs along Y (camera turned 90°), to check Auto and the turned frames end to end.
- Darks and biases at the lights' gain and exposure, to check the calibration path without the pedestal match.

## What a tester should send

Through Help › **User Feedback** (or a download link in the message):

1. One **stack** made by Star ExTractor (Stacks\\<night>\\…_S.fit).
2. **One raw light** with its header, with the observatory location removed (SITELAT, SITELONG, SITEELEV,
   OBSGEO-*), or say that it may be kept private.
3. A **lamp frame** (neon, argon) if you have one.
4. Which way the spectrum runs on the sensor, and what Settings › Equipment's *Last frame* said.
5. The Log panel text of the night (the feedback tab attaches it when *Attach the application log* is ticked).
