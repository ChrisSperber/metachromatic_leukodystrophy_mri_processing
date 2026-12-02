"""Recompute NODDI parameter maps for validation.

Changes compared to the original NODDI pipeline:
- Use original b-values without forced shell assignment.
- Regenerate AMICO kernels for each session.
- Store all newly generated files outside the data master.

Note: This modification was introduced to fix an issue with flat NDI maps in controls, likely caused
    by reusing parameters across subjects due to kernel re-creation

Outputs:
- NDI, ODI and FWF maps with BIDS-like filenames.
- Intermediate AMICO files and acquisition schemes.

"""

# %%
# Imports and configuration

import shutil
import time
from pathlib import Path

import amico
import numpy as np
import pandas as pd
from amico.util import fsl2scheme

from mld_tbss.config import ORIGINAL_PROJECT_ROOT_DIR

DATA_MASTER_DIR = ORIGINAL_PROJECT_ROOT_DIR / "mld_data_master_2026"
NODDI_INPUT_DIR = DATA_MASTER_DIR / "derivatives" / "noddi_temp"
INVENTORY_FILE = DATA_MASTER_DIR / "imaging_file_manifest.csv"

OUTPUT_ROOT = Path.home() / "projects" / "temp_noddi_test"
WORK_DIR = OUTPUT_ROOT / "work"

TEST_MODE = False
OVERWRITE = False
NODDI_MAPS = ("NDI", "ODI", "FWF")

# %%
# Load inventory and select sessions

inventory = pd.read_csv(INVENTORY_FILE)

if TEST_MODE:
    inventory = inventory.head(1)

print(f"Selected sessions: {len(inventory)}")

# %%
# Initialize AMICO

amico.setup()

# %%
# Run NODDI fitting

completed = 0
skipped = 0
failed = []

for _, row in inventory.iterrows():
    subject = f"sub-{row['SubjectID']}"
    session = f"ses-{row['SessionID']}"

    input_dir = NODDI_INPUT_DIR / subject / session / "dwi"
    output_dir = OUTPUT_ROOT / subject / session / "noddi"
    session_work_dir = WORK_DIR / subject / session

    output_files = {
        name: output_dir / f"{subject}_{session}_model-NODDI_param-{name}_dwimap.nii.gz"
        for name in NODDI_MAPS
    }

    if not OVERWRITE and all(p.exists() for p in output_files.values()):
        print(f"SKIP: {subject}/{session} (outputs exist)")
        skipped += 1
        continue

    required_files = [
        input_dir / "dwi.nii.gz",
        input_dir / "dwi.bval",
        input_dir / "dwi.bvec",
        input_dir / "mask.nii.gz",
    ]

    if not all(p.is_file() for p in required_files):
        print(f"SKIP: {subject}/{session} (missing input files)")
        skipped += 1
        continue

    print(f"\nProcessing {subject}/{session}")
    start = time.perf_counter()

    try:
        session_work_dir.mkdir(parents=True, exist_ok=True)

        # Report original b-values
        bvals = np.loadtxt(input_dir / "dwi.bval")
        unique_bvals, counts = np.unique(bvals, return_counts=True)

        print(f"B-values: {unique_bvals}")
        print(f"Volume counts: {counts}")

        # Create AMICO acquisition scheme without forced shell assignment
        scheme_file = session_work_dir / "dwi.scheme"

        fsl2scheme(
            str(input_dir / "dwi.bval"),
            str(input_dir / "dwi.bvec"),
            str(scheme_file),
        )

        # Initialize evaluation outside the data master
        ae = amico.Evaluation(
            str(WORK_DIR),
            f"{subject}/{session}",
        )

        ae.load_data(
            dwi_filename=str(input_dir / "dwi.nii.gz"),
            scheme_filename=str(scheme_file),
            mask_filename=str(input_dir / "mask.nii.gz"),
            b0_thr=0,
        )

        # Fit NODDI with regenerated kernels
        ae.set_model("NODDI")
        ae.generate_kernels(regenerate=True)
        ae.load_kernels()
        ae.fit()
        ae.save_results()

        # Copy parameter maps using BIDS-like filenames
        result_dir = session_work_dir / "AMICO" / "NODDI"
        output_dir.mkdir(parents=True, exist_ok=True)

        for name in NODDI_MAPS:
            source = result_dir / f"fit_{name}.nii.gz"
            shutil.copy2(source, output_files[name])

        completed += 1
        elapsed = (time.perf_counter() - start) / 60
        print(f"DONE: {subject}/{session} ({elapsed:.1f} min)")

    except Exception as exc:
        print(f"FAILED: {subject}/{session}: {exc}")
        failed.append((subject, session, str(exc)))

# %%
# Summary

print(f"Completed: {completed}")
print(f"Skipped:   {skipped}")
print(f"Failed:    {len(failed)}")

for subject, session, error in failed:
    print(f"  {subject}/{session}: {error}")
