# ForensiX pipelines, copied for CaseLens

This folder holds the image and document pipeline code of **ForensiX AI**, copied so that CaseLens can
run it. It is not CaseLens code. CaseLens works without it.

- **Source:** https://github.com/SriramKannan2005/Forensix-ai, commit
  `1b079a31203accaeea43fa81523e02460bc407b0`, copied on 31 December 2026 from the owner's own copy.
- **Team, as ForensiX lists it** (`TEAM_GENERAL` in its `frontend/src/api/fixtures.ts`): K. Sriram,
  R. Venkatesh, T. Vignesh, M. Velmurugan. It lists no roles for them.
- **Permission:** the owner of CaseLens confirmed on 31 December 2026 that the ForensiX team and the guide
  agree to this copy. ForensiX has no licence file, so this copy gives nobody else any rights to it.

## What was copied

`image_pipeline/`, `document_pipeline/`, five files of `core/` (`__init__`, `schema`, `logging`,
`accuracy_display`, `document_pipeline_runner`) and `models/calibration.json`. Only files that are in
Git there were copied. No `.env`, key, upload, dataset or evaluation image was.

## What was changed

- `core/document_pipeline_runner.py`: the two calls to the language model specialists (local and cloud)
  were removed, and the specialists themselves were not copied. There is no other network call in this
  code.
- `requirements.txt`: cut to the six packages that this code imports, with the same versions.
- `caselens_run.py`: new, written for CaseLens. It switches network access off, runs one job and returns
  only listed fields. ForensiX's own log file, which holds a verdict for every file, is switched off. The ForensiX verdict and overall score are not passed on, and neither is a location.

## Known limits of the copied code

An automated review of the copy found these on 31 December 2026. They were left as they are, because
CaseLens reuses this code and does not rewrite it. They are for the ForensiX team.

- Several readers unpack a compressed part of a document without a size limit of their own. In CaseLens
  the whole process may use 4 GB of memory and 300 seconds, and past that the check gives no result.
- `pdf/incremental_update_chain.py` looks only at the newest signature, and does not check any signature
  cryptographically. A later signature can hide a change made after an earlier one.
- `ooxml/relationship_graph_audit.py` skips one of its checks if it cannot read every part's local
  header, and does not say so.

So "no indicators" never means that a document is unchanged, and the screen says so.

Comments in the copied files name files and tests that exist only in ForensiX.

## Setting it up on a computer

Neither the model nor the environment is in Git. From the CaseLens folder:

```powershell
py -3.9 -m venv forensix\.venv
forensix\.venv\Scripts\python -m pip install -r forensix\requirements.txt
copy <your ForensiX folder>\models\model.pt forensix\models\model.pt
```

CaseLens starts it by itself. It uses only the `model.pt` with the SHA-256 in `caselens/forensix.py`,
because the error rates it shows were measured with that file.
