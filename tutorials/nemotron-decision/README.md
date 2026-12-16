# Nemotron 3.5 Decision: three practical applications, with fine-tuning

`nemotron_decision_applications.ipynb` builds three bounded-decision applications on open data.
Each one has a classical baseline, a zero-shot run, LoRA fine-tuning, calibration, and thresholds
chosen for automate vs. escalate.

| App | Dataset (also on Kaggle) | Decision |
|---|---|---|
| E-commerce ticket triage | Bitext Customer Support (HF `bitext/Bitext-customer-support-llm-chatbot-training-dataset`) | department (4) + intent (27): route or escalate |
| Fintech credit risk gate | Statlog German Credit (UCI) | P(bad risk): approve / decline / manual review at minimum expected cost |
| Agent security gate | `deepset/prompt-injections` | P(injection): allow / block / second opinion |

The last sections join the three into one agent pipeline (gate → triage → route or escalate),
save the LoRA adapter and fitted policy, and export the labels as JSONL for post-training
Nemotron 3.5 Decision with NeMo AutoModel.

## Backends
* `EndpointBackend`: a Nemotron 3.5 Decision server on `/v1/systemone` (vLLM, SGLang or hosted).
  Set `DECISION_URL` (and `DECISION_MODEL`, `DECISION_API_KEY` if needed). The real model then
  appears in every table.
* `LocalScoringBackend`: any Hugging Face causal LM, scored over option letters in one forward
  pass. This is the backend that gets fine-tuned. Set `LOCAL_MODEL` (default
  `Qwen/Qwen2.5-1.5B-Instruct`).

## Run
```bash
pip install "transformers>=4.56" peft datasets scikit-learn pandas matplotlib requests tqdm torch
jupyter lab nemotron_decision_applications.ipynb          # GPU recommended (~8 GB for 1.5B + LoRA)
DECISION_SMOKE=1 jupyter lab ...                          # 1-minute CPU plumbing check, numbers meaningless
```

## Caveats
* The response parser in `EndpointBackend` accepts a per-question `probabilities` map or list, or
  `noul`. Print `Decision.raw` once against your server and adjust `_probs_from_answer` if needed.
* The JSONL export mirrors the inference request (`state`, `questions`) plus `labels`. Check it
  against the field names the NeMo AutoModel recipe expects before training.
* German Credit: protected attributes (sex / marital status, age, foreign worker) are removed from
  the state. Audit outcomes by group before any real use.
