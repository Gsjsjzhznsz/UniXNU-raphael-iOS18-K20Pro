Prebuilt Chlorophyll dylibs for the raphael A640, from the upstream Bergamota release
`bgmtl-20261025` (`https://github.com/ry-diffusion/Bergamota/releases/download/bgmtl-20261025/bgmtl-dylibs-20261025.tar.gz`):

- `bgmtl-inject.dylib`, `libbgair.dylib`, `libdrm.2.dylib` (arm64e, MIT/Mesa)

Renegade's `bgmtl()` stages the dylibs into `/usr/local/lib/bgmtl` and links the Metal device into
MercuryPosterExtension.

The upstream fork also kept its own dropbear key here (`id_ed25519.pub`) and the CI put it into
`/var/root/.ssh/authorized_keys` of every root it built, so the holder of the matching private key could log in
as root. It has been removed (see SECURITY-REVIEW.zh-TW.md): the root now gets only the key you pass as the
`ssh_pubkey` workflow input (or `RENEGADE_SSH_PUBKEY` / your own `~/.ssh/*.pub` for local builds), or none.

These dylibs are binaries that were not built from source here; verify them against the upstream release
tarball before trusting them.
