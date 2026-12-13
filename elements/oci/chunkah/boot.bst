# Chunkah ownership TSV for the boot layer artifact.
kind: chunkah-ownership

build-depends:
  - oci/layers/boot.bst
  - oci/layers/boot-stack.bst

config:
  layer-dependency: oci/layers/boot.bst
  provenance-dependencies:
    - oci/layers/boot-stack.bst
