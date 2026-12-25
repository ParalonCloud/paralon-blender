# Security

## Reporting a vulnerability

Please email **contact@paraloncloud.com** with what you found and how to reproduce it. Do not
open a public issue for a vulnerability. We answer within two business days.

## What this add-on can do

- It connects through your browser and gets a key of its own, with the Rendering permission only.
  The key is kept in Blender's folder for this add-on, readable by your user. **Disconnect** in the
  add-on's preferences revokes it, and so does Console → API keys on paraloncloud.com.
- It sends a packed copy of the open scene when you press a render button, and nothing before that.
  With **Allow Online Access** off in Blender it does not use the network.
- A render uses your free minutes first, then your credits.

## Where it comes from

Every release is built from its tag by this repository's `release` workflow, with a provenance
attestation: `gh attestation verify paraloncloud.zip --repo ParalonCloud/paralon-blender`.
