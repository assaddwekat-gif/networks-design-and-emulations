# ASSADNET — source and quick start

## Project materials

- [Research paper](../AssadDwekatVRN.pdf) and [editable Overleaf source](docs/paper/AssadDwekatVRN.zip)
- [Interactive vrnetlab presentation](docs/presentation/index.html) — download and open locally in a browser. No lab setup is required.
- [PowerPoint](docs/presentation/ASSADNET.pptx) and [PDF slides](docs/presentation/ASSADNET.pdf)
- [Trial exports](research/Datasets), [experiment notes](research/README.txt) and [screenshots](docs/screenshots)

The comparison uses 15 native trials and the last five rows of the hybrid export. The first three hybrid rows document two pre-tuning attempts and one validation run. HTTP recovery measures application availability. It does not directly measure BGP convergence.

Author: Assad | Network Design | 2026

## Provenance and limitations
The native topologies, configurations and generator are copied from the supplied pre-hybrid backup. The final hybrid dashboard and native research runner are exact copies of the supplied standalone Python files. Hybrid topology and RouterOS/FRR configuration were reconstructed from the successful commands in the project conversation, including Nablus-to-Alpha timers 1/3 seconds. The launcher was adapted from the backup to open the final dashboard. The password is supplied via environment rather than stored in the topology. This package has not been deployed end-to-end in a fresh environment; compare it against the live VM before replacing any working files. Do not deploy over running labs with the same names. No RouterOS disk, vendor image, Docker image, virtual machine, or exact vrnetlab commit is included. The original generator generates the three native labs only; it does not generate Hybrid.

## Prerequisites
Ubuntu x86-64, Docker with working user access, Containerlab (recorded 0.83.0), Python 3 and venv, SSH, sshpass (for RouterOS inspector). Recorded FRR image: quay.io/frrouting/frr:containerlab-10.7.1. HTTP service image: python:3.12-alpine. The hybrid lab uses a local vrnetlab/mikrotik_routeros:7.24.7 image with QEMU software emulation. Software-emulated setup is a lab workaround, not the standard mikrotik_ros kind.

## Set up in a fresh isolated VM / lab
From this AssadNet directory:
```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
sudo apt install -y sshpass
docker pull quay.io/frrouting/frr:containerlab-10.7.1
docker pull python:3.12-alpine
```
For the Hybrid image, use the instructor-provided repository https://github.com/srl-labs/vrnetlab and obtain the official CHR 7.24.7 VMDK ZIP from MikroTik. In the repository's mikrotik/routeros directory, unzip the VMDK and run `make docker-image`; confirm the expected image tag exists. The recorded build used this method; exact repository revision is unavailable. Follow vendor licensing and upstream build instructions. Do not distribute vendor images without permission.

Deploy the native labs separately as needed:
```sh
sudo containerlab deploy -t topology/static.clab.yml
sudo containerlab deploy -t topology/floating.clab.yml
sudo containerlab deploy -t topology/bgp.clab.yml
```
For the reconstructed Hybrid topology, set a private lab-only alphanumeric password (no spaces or shell punctuation) in the same shell. The topology uses Containerlab environment substitution. Confirm the resolved password and guest bootstrap work on your version before proceeding; never publish bootstrap logs or the password.
```sh
read -rsp 'RouterOS lab password: ' ASSADNET_ROUTEROS_PASSWORD; echo
export ASSADNET_ROUTEROS_PASSWORD
sudo --preserve-env=ASSADNET_ROUTEROS_PASSWORD containerlab deploy -t topology/hybrid.clab.yml
```
Verify readiness and both BGP peers:
```sh
docker inspect --format '{{.State.Health.Status}}' clab-assadnet-hybrid-isp-alpha
docker top clab-assadnet-hybrid-isp-alpha
docker exec clab-assadnet-hybrid-nablus vtysh -c 'show ip bgp summary'
docker exec clab-assadnet-hybrid-nablus vtysh -c 'show ip bgp neighbors 10.0.1.1' | grep -iE 'hold time|keepalive interval'
docker exec clab-assadnet-hybrid-nablus ping -I 10.255.1.1 -c 5 10.255.2.1
```
Expected negotiated timers: hold 3 s, keepalive 1 s. Keep the same password environment variable in the dashboard shell. Start with `bash start.sh` (or `chmod +x start.sh; ./start.sh`). The dashboard is local-only on 127.0.0.1:8080. On Windows, open a separate SSH tunnel: `ssh -N -L 8080:127.0.0.1:8080 USER@VM_IP`. Leave both sessions open, then browse http://localhost:8080. Select the deployed lab, start service, Test HTTP, then HTTP failover test. Restore the primary link and verify both primary routes before each repeat. The native research runner supports static/floating/bgp only; Hybrid trials were run manually. Never run manual controls during automated experiments.

The dashboard reports Linux link endpoint state, not guest carrier state; signals are illustrative. HTTP recovery is sampled application recovery, not exact BGP convergence. The final native and hybrid measurements use different timer/virtualization conditions.
