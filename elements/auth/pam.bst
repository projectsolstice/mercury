# Keep fingerprint auth before homed with password fallback. In passwd,
# substack lets pam_oo7 rekey after pam_unix returns sufficient success.
kind: import

sources:
- kind: local
  path: files/pam

runtime-depends:
- freedesktop-sdk.bst:components/linux-pam.bst
- freedesktop-sdk.bst:components/shadow.bst

public:
  bst:
    overlap-whitelist:
    - /etc/pam.d/system-auth
    - /etc/pam.d/passwd
