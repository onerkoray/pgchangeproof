# Public verification material

- release-1.0.1.pub (8dd332dbecb40503) authenticates the development package inventory, the Linux release descriptor and its checksums.
- evidence-1.0.1.pub and evidence-1.0.1.json (70b77575247e4402) validate the twelve historical live-recordings. These fixtures retain their original 1.0.1 trust store.
- demo-ci.pub and demo-keyring.json (5954792f0c356104) are only for historical ci-recordings. The 1.0.0 distribution included their demo private key. Anyone with a copy could sign under that identifier. Never configure it as a release or CI authority.

All keys here are local test identities. The two new signing keys were generated separately for this delivery and excluded from it. Do not treat a bundled public key as an independent anchor. Use a separately confirmed full public-key digest and a trusted verifier. Generate new externally controlled keys before publishing.

The 1.1.0 lab release key is `release-1.1.0.pub`. The separate `evidence-1.1.0.pub` and `evidence-1.1.0.json` cover the 18 signed records under validation. No private key belongs in this directory.

For 1.2.0, `evidence-1.2.0.pub` and `evidence-1.2.0.json` authenticate 39 analysis records. The browser uses this key by default. `release-1.2.0.pub` checks the two lab inventories and Linux release descriptors. Use independent trust anchors in production.

For 1.3.0 the release inventory uses `release-1.3.0.pub`. The calibration recordings use `evidence-1.3.0.pub` and its single-key trust store `evidence-1.3.0.json`. These two disposable identities are independent. No private material is distributed.

For 1.4.0, use `evidence-1.4.0.json` to replay the six synthetic qualification recordings and `release-1.4.0.pub` to verify the local inventories. These public identities have separate purposes. The approval and offline signing integration tests create their own short-lived key pairs outside the repository. Neither released lab identity is accepted as a production signing or approval key.

For 1.5.0 use evidence-1.5.0.json for the six historical lab receipts in qualification-150 and release-1.5.0.pub for the distribution. The previous six receipts are under qualification-140. The two roles use separate disposable lab keys. Obtain a trusted public key independently before relying on a signature.

For 1.6.0 use evidence-1.6.0.json to verify the current synthetic receipts and release-1.6.0.pub for local distributions. Use distinct operator-controlled credentials for approval, production release signing and history collection. No private keys are distributed.

For 1.7.0 the public trust store evidence-1.7.0.json covers six current Docker records and three native stress files. Use release-1.7.0.pub for the distribution inventory. Earlier 1.6.0 receipts are in qualification-160. Every bundled key is for lab verification only.

For 1.8.0 the lab trust store evidence-1.8.0.json covers the native contention series and six Docker receipts. The separate release-1.8.0.pub verifies snapshot inventories and the Linux distribution. The historical 1.7.0 Docker evidence is in qualification-170. These lab identities have no authority over production releases.

For 1.9.0 the lab trust store evidence-1.9.0.json covers the endurance, smoke, WAL and Docker receipts and the set manifest. Verify both archive inventories with release-1.9.0.pub. Both identities are disposable lab keys. Private material is excluded. The previous Docker fixtures are in qualification-180.

For 2.0.0, evidence-2.0.0.json authenticates six Docker, three daily, three short and nine drill receipts and both ordered set manifests. The short set has its own three drills under soak-smoke/drills. The separate release-2.0.0.pub key verifies signed inventories and the Linux test package. Both are lab identities. Use an independent channel to authenticate keys before relying on signatures.

The 2.0.0 lab key also signs the three paired promotion timing records. These independent experiments never grant admission.

The standalone runner generates a fresh lab key per campaign. The daily reviewer uses keys/daily-2.4.0.pub only after an operator authenticates a completed day and imports its key. That key is absent in previews. The independent canary uses canary/lab.pub. Receipts in diagnostics/interrupted-2 use keys/evidence-2.0.0.json.

For 2.1.0, use evidence-2.1.0.json for six Docker receipts and three native HA recordings. The release-2.1.0.pub identity signs package inventories and the Linux distribution. The one-minute recovery smoke has a separate temporary authority in smoke-210/lab.pub. None of these keys grants daily qualification or production trust.

The 2.2.0 evidence keyring authenticates three VM observations, six Docker receipts and a diagnostic checkpoint. The checkpoint binds the first ten minutes of all three streams and the first three independently signed native recovery drills. Its lab public key belongs only to that campaign. The 2.2.0 release key verifies the signed snapshot inventories and the development Linux package. Production keys and deployment credentials are excluded.

## 2.3.0 preview

The evidence key authenticates six Docker receipts and three trials each for VM partition and local synchronous quorum. The package key authenticates the lab distribution and file inventories. The smoke and canary directories contain distinct campaign public keys. No production trust root is included. Independently authenticate public key fingerprints before using evidence for decisions.

## 2.4.0 preview

The evidence key signs six Docker receipts and fifteen compound failover trials. The package key signs the lab distribution and the file inventories. The canary-240 and daily-240 directories carry the public key of their own campaign. The custody drill creates and destroys its own keys. No production trust root is included.
