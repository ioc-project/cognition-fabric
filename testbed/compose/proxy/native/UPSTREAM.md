<!-- Copyright 2026 Cisco Systems, Inc. and its affiliates

     SPDX-License-Identifier: Apache-2.0 -->

# Native Envoy runtime assets

These Apache-2.0 assets come from
[Enforcement Proxy revision 59399ccec05b5281faf9127a98254435d3f4a120](https://github.com/ioc-project/enforcement-proxy/tree/59399ccec05b5281faf9127a98254435d3f4a120).
The upstream license is included as `LICENSE.txt`. Adapted files retain their
original notices and carry a modification notice and pinned source URL.

| File | Copy | Adaptations |
| --- | --- | --- |
| `scripts/lib/literal_dotenv.py` | Verbatim | None |
| `scripts/runtime/adapter_controller.py` | Adapted | Native Docker/Envoy lifecycle only; explicit supplied images and installation inputs; no default dotenv/parent Compose discovery, shell resolver, host compilation or host-controller actions; status/idle stop use the validated virgin-storage manifest fallback; quiet interrupt handling |
| `scripts/runtime/native_storage.py` | Adapted | Requires the supplied operator image; removes unused adapter input mounts and implicit local/floating image defaults |
| `deployments/compose/enforcement-proxy-runtime/compose.yaml` | Adapted | Envoy/installers/operator only; published image inputs; no build contexts or unused adapter recipes |
| `LICENSE.txt` | Verbatim | None |

The shared MAS launcher pulls the selected image tags before enrollment. Native
storage ownership, signed controller state and retirement checks remain in the
upstream helpers. The controller alone mounts the Docker socket and its private
state volume. Application agents do not receive either mount.

Application recipes and identity files belong to each MAS example under
`samples/mas/` at the testbed root. All runtime source/configuration assets are
included in this folder; the launcher does not fetch upstream source at runtime.
