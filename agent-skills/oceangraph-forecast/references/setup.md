# OceanGraph Forecast Setup

Read the full installation guide before configuring this edition: [中文](../SETUP.zh-CN.md) or [English](../SETUP.en.md).

Use this mode on a new computer or when a remote stage cannot connect. Guide
configuration without asking for secrets in chat.

## Setup Sequence

1. Establish that ChatGPT Desktop or a local the host agent runtime is available: these
   Python resources need local execution. Check Python 3.10+ and OpenSSH.
2. Check which required services are configured. Configure the files below or
   matching environment variables in the local runtime. Nonempty local config
   values take precedence over environment values; changing an environment
   variable does not override a populated local value.
3. XiHe uses `scripts/predictor_config.py`: `OFR_SSH_HOST`, `OFR_SSH_PORT`,
   `OFR_SSH_USER`, `OFR_SSH_KEY`, `XIHE_BASE_DIR`, `XIHE_PYTHON_PATH`.
4. Visualization uses `scripts/visualizer_config.py`: `OFR_SSH_HOST`,
   `OFR_SSH_PORT`, `OFR_SSH_USER`, `OFR_SSH_KEY`, `SERVER_DATA_DIR`,
   `SERVER_PYTHON`. Prediction and visualization may share a host/account;
   establish the actual settings instead of assuming they match.
5. OceanGraph uses `scripts/retriever_config.py`: `OCEANGRAPH_BASE_URL` and
   `OCEANGRAPH_TOKEN`; when required, set `OCEANGRAPH_NAME`, `OCEANGRAPH_EMAIL`,
   `OCEANGRAPH_ORGANIZATION`, and `OCEANGRAPH_USE_CASE`. The optional email-code
   flow uses `OCEANGRAPH_EMAIL_CODE`. Keep `OCEANGRAPH_AUTO_SEND_CODE` disabled
   unless the user explicitly needs verification-code sending. See
   [retrieve.md](retrieve.md) for authentication/API troubleshooting.
6. Explain that workflow code does not provide XiHe model weights, remote
   NetCDF data, server-side Python environments, SSH keys, or new OceanGraph
   access. Configure your own
   service access as described in the installation guides.
7. After configuration, offer or perform a small connection/input-availability
   check within the user's request. Do not start a forecast unless requested.

## Safety and Output

- Never request private-key contents, passwords, tokens, or API keys in chat.
- Do not print config values or secrets in setup summaries or reports.
- Blank configuration does not establish that access exists. State which
  required remote service is unconfigured when a stage cannot run.
- Keep the three configurations separate so prediction and visualization can
  continue to use different hosts, users, paths, and interpreters.
