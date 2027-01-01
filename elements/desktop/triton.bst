kind: manual

sources:
- kind: git_repo
  url: github:projectsolstice/triton.git
  track: 'r[0-9]*'
  ref: r552-0-gc39d3ee40fbfe2e545f08fd077aad50eb29858ff

# Generated from Cargo.lock by scripts/generate_cargo_sources.py.
- kind: cargo2
  url: crates:crates
  ref:
  - kind: registry
    name: adler2
    version: 2.0.1
    sha: 320119579fcad9c21884f5c4861d16174d0e06250625266f50fe6898340abefa
  - kind: registry
    name: adler32furious
    version: 0.1.2
    sha: 5a7de6b57eacbfc41e2b56113b8ddc1e884ec7f65c10f8613d90923444f195bc
  - kind: registry
    name: aes
    version: 0.8.4
    sha: b169f7a6d4742236a0a00c541b845991d0ac43e546831af1249753ab4c3aa3a0
  - kind: registry
    name: ahash
    version: 0.8.17
    sha: ee2b2e91eb5db869ce567ad25f44ac14e1e3d1017d9866214b4314c108909860
  - kind: registry
    name: aho-corasick
    version: 1.1.5
    sha: c982642fa9e8606056828ee9a8505737230110bb1099153c79efe865c59d12ba
  - kind: registry
    name: android_system_properties
    version: 0.1.7
    sha: 204ddd8b860c1ff4b89d3cef1d23180caa4d0c34d34c9c2b009bc441ffb94d0f
  - kind: registry
    name: anstream
    version: 1.0.1
    sha: 85c097ce94629611e0a15ef1078a2fe2ce3b4a0f4b44708e85eeb09dd5f188eb
  - kind: registry
    name: anstyle
    version: 1.0.15
    sha: 6c7a9e344b352bef7873e51ff425c2f90d5aa2a252db2b84289c93ff30beb3d7
  - kind: registry
    name: anstyle-parse
    version: 1.0.1
    sha: a0571a23d2188b4aae7adc1df454cc81d6232cf37674fa717ac119f6c74d0dc1
  - kind: registry
    name: anstyle-query
    version: 1.1.6
    sha: 76a5cf9d05ffa9c878c447b33b069605e890ebcd36d2761f86367873c2ecaa7f
  - kind: registry
    name: anstyle-wincon
    version: 3.0.12
    sha: 2c2d00c1b2d84cef823d89d4da02ad8ff1e76c969e029da990b40f16dc834221
  - kind: registry
    name: anyhow
    version: 1.0.105
    sha: 2cb931c189b85683d69a5cfad41d4d418671e1ac413dd209f3f2fc31e3cfd902
  - kind: registry
    name: arrayref
    version: 0.3.9
    sha: 76a2e8124351fda1ef8aaaa3bbd7ebbcb486bbcd4225aca0aa0d84bb2db8fecb
  - kind: registry
    name: arrayvec
    version: 0.7.9
    sha: 47a64a0fd06e123e9e3cf3ad01432af17dcab8185e8023edcf184fe696f9675d
  - kind: registry
    name: async-trait
    version: 0.1.95
    sha: 1e479a42d1e9018dfd6bc42c7c719078ec5a9f697a53520cbdf076569af6fcf9
  - kind: registry
    name: autocfg
    version: 1.5.2
    sha: 107d767ae7f210ff0fc54d5c3a5b82d419af40bac5d038cc0a8a85c1c9720d0c
  - kind: registry
    name: base64
    version: 0.22.1
    sha: 72b3254f16251a8381aa12e40e3c4d2f0199f8c6508fbecb9d91f575e0fbb8c6
  - kind: registry
    name: bitflags
    version: 1.3.2
    sha: bef38d45163c2f1dde094a7dfd33ccf595c92905c8f8f4fdc18d06fb1037718a
  - kind: registry
    name: bitflags
    version: 2.13.2
    sha: 3ded4057c258ba199e2d26386d3af3780957ecaee6c4ef4041c6b4b8b97c0b06
  - kind: registry
    name: block-buffer
    version: 0.10.4
    sha: 3078c7629b62d3f0439517fa394996acacc5cbc91c5a20d8c658e77abd503a71
  - kind: registry
    name: block-padding
    version: 0.3.3
    sha: a8894febbff9f758034a5b8e12d87918f56dfc64a8e1fe757d65e29041538d93
  - kind: registry
    name: bumpalo
    version: 3.20.4
    sha: 87a0cf66fd1eb2fb7b822cb78370d82303750809bc6ba855f3f58e517d3238db
  - kind: registry
    name: bytemuck
    version: 1.25.2
    sha: 95832e849adfb21180ccb6826a99da14e5d266ae5c2e668e1602cf234f153797
  - kind: registry
    name: bytemuck_derive
    version: 1.12.1
    sha: 6a1f896587b6f2c069c73d2f0913e2d590c3990285cd2f0b6aa02b786b4c679c
  - kind: registry
    name: byteorder-lite
    version: 0.1.0
    sha: 8f1fe948ff07f4bd06c30984e69f5b4899c516a3ef74f34df92a2df2ab535495
  - kind: registry
    name: bytes
    version: 1.12.2
    sha: 776dfebd015e2d8732c684a2c71003674ccb49457b539b9e82151ba38e96dd7c
  - kind: registry
    name: calcard
    version: 0.3.14
    sha: c601473ec15a875626bce73db1a1f0fc81e9c949ca25f1463b714947c0a70a1f
  - kind: registry
    name: calloop
    version: 0.14.5
    sha: 43b32313e937c8721c9d17ee9bf60699a6402b4b7c2cb6ac1bee0ffcaa4b4e5e
  - kind: registry
    name: calloop-wayland-source
    version: 0.4.2
    sha: 7a880c6498e560cfad23e5a13ef48fcbc3a30839df17a421c5d265c4d9458e26
  - kind: registry
    name: cbc
    version: 0.1.2
    sha: 26b52a9543ae338f279b96b0b9fed9c8093744685043739079ce85cd58f289a6
  - kind: registry
    name: cc
    version: 1.16.0
    sha: 7739e4728d64ba8d226aaa7b43327ae0f9c96845bd55e846e2611132900b3be4
  - kind: registry
    name: cfg-if
    version: 1.0.5
    sha: 4e7648175b45a9a48536d676f68d918270699102aa8dab5496df06904c914600
  - kind: registry
    name: chrono
    version: 0.4.46
    sha: 5431821880927e54cba8ee9780c01a498b96e7ae3e8fc9916bdd85c073c1e8cb
  - kind: registry
    name: chrono-tz
    version: 0.10.4
    sha: a6139a8597ed92cf816dfb33f5dd6cf0bb93a6adc938f11039f371bc5bcd26c3
  - kind: registry
    name: cipher
    version: 0.4.4
    sha: 773f3b9af64447d2ce9850330c473515014aa235e6a783b02db81ff39e4a3dad
  - kind: registry
    name: clap
    version: 4.6.10
    sha: 50066ca966813ca8957ee15361752f19424a8ff620dbe9c8993d9f99d99b04b3
  - kind: registry
    name: clap_builder
    version: 4.6.10
    sha: a0ed97c96ef4efb3cc84e09fa388df4463e7cc3224ec38d7b1d9e45749333590
  - kind: registry
    name: clap_derive
    version: 4.6.9
    sha: b4c174f11f949b9ca8c60580925e282b9cbd5454750e506f08648b2038080cd7
  - kind: registry
    name: clap_lex
    version: 1.1.2
    sha: e0921b3876b3a1df8a1c9f912e7f94342458022c2e84288015893d83c4d62a79
  - kind: registry
    name: color_quant
    version: 1.1.0
    sha: 3d7b894f5411737b7867f4827955924d7c254fc9f4d91a6aad6b097804b1018b
  - kind: registry
    name: colorchoice
    version: 1.0.6
    sha: 8f7f11958434c85b6efac08f8299dc08bd263184ce080232e2168940cda4368e
  - kind: registry
    name: concurrent-queue
    version: 2.5.0
    sha: 4ca0197aee26d1ae37445ee532fefce43251d24cc7c166799f4d46817f1d3973
  - kind: registry
    name: core-foundation-sys
    version: 0.8.7
    sha: 773648b94d0e5d620f64f280777445740e61fe701025087ec8b57f45c791888b
  - kind: registry
    name: core_maths
    version: 0.1.1
    sha: 77745e017f5edba1a9c1d854f6f3a52dac8a12dd5af5d2f54aecf61e43d80d30
  - kind: registry
    name: cosmic-text
    version: 0.15.0
    sha: 173852283a9a57a3cbe365d86e74dc428a09c50421477d5ad6fe9d9509e37737
  - kind: registry
    name: cpufeatures
    version: 0.2.17
    sha: 59ed5838eebb26a2bb2e58f6d5b5316989ae9d08bab10e0e6d103e656d1b0280
  - kind: registry
    name: crc32fast
    version: 1.5.6
    sha: fd9ae8fcb3ea71b0b26338b4ffb13006bb175de8fd07921089a906ce7e5e6945
  - kind: registry
    name: crossbeam-utils
    version: 0.8.23
    sha: a31eee39dddec8330830986fcd7625edb5a24ec90ea038215273bbc3adb08ac6
  - kind: registry
    name: crypto-common
    version: 0.1.7
    sha: 78c8292055d1c1df0cce5d180393dc8cce0abec0a7102adb6c7b1eef6016d60a
  - kind: registry
    name: cursor-icon
    version: 1.2.0
    sha: f27ae1dd37df86211c42e150270f82743308803d90a6f6e6651cd730d5e1732f
  - kind: registry
    name: data-url
    version: 0.3.2
    sha: be1e0bca6c3637f992fc1cc7cbc52a78c1ef6db076dbf1059c4323d6a2048376
  - kind: registry
    name: digest
    version: 0.10.7
    sha: 9ed9a281f7bc9b7576e61468ba615a66a5c8cfdff42420a70aa82701a3b1e292
  - kind: registry
    name: dlib
    version: 0.5.3
    sha: ab8ecd87370524b461f8557c119c405552c396ed91fc0a8eec68679eab26f94a
  - kind: registry
    name: downcast-rs
    version: 1.2.1
    sha: 75b325c5dbd37f80359721ad39aca5a29fb04c89279657cffdda8736d0c0b9d2
  - kind: registry
    name: endi
    version: 1.1.1
    sha: 66b7e2430c6dff6a955451e2cfc438f09cea1965a9d6f87f7e3b90decc014099
  - kind: registry
    name: equivalent
    version: 1.0.3
    sha: 00d174d5400e5e8fd687ad1049e2f578285fa914201b1af7e8b112a4546bd826
  - kind: registry
    name: errno
    version: 0.3.15
    sha: e35d6e78f4cebb90e51d543db8fe41528851d6deeef6ef21ebd4bfdc1e784776
  - kind: registry
    name: etagere
    version: 0.2.15
    sha: fc89bf99e5dc15954a60f707c1e09d7540e5cd9af85fa75caa0b510bc08c5342
  - kind: registry
    name: euclid
    version: 0.22.14
    sha: f1a05365e3b1c6d1650318537c7460c6923f1abdd272ad6842baa2b509957a06
  - kind: registry
    name: fastrand
    version: 2.5.0
    sha: da7c62ceae207dd37ea5b845da6a0696c799f85e97da1ab5b7910be3c1c80223
  - kind: registry
    name: fdeflate
    version: 0.3.7
    sha: 1e6853b52649d4ac5c0bd02320cddc5ba956bdb407c4b75a2c6b75bf51500f8c
  - kind: registry
    name: find-msvc-tools
    version: 0.1.18
    sha: 4bdf85a5bc8b49a7a104626cda0d7687a65acf630529b5486b88f92a0d1160c1
  - kind: registry
    name: flate2
    version: 1.2.0
    sha: 975a0ab832310b6b56696e262b2e54af2f39ef6bdf51a5b82a2f559d5e3986c7
  - kind: registry
    name: float-cmp
    version: 0.9.0
    sha: 98de4bbd547a563b716d8dfa9aad1cb19bfab00f4fa09a6a4ed21dbcf44ce9c4
  - kind: registry
    name: foldhash
    version: 0.2.0
    sha: 77ce24cb58228fbb8aa041425bb1050850ac19177686ea6e0f41a70416f56fdb
  - kind: registry
    name: font-types
    version: 0.10.1
    sha: 39a654f404bbcbd48ea58c617c2993ee91d1cb63727a37bf2323a4edeed1b8c5
  - kind: registry
    name: font-types
    version: 0.12.7
    sha: 835ae9d781464a79026cde387f9cbc650c9a4909d7cf7e658b127e3c35d2f35d
  - kind: registry
    name: fontdb
    version: 0.23.0
    sha: 457e789b3d1202543297a350643cf459f836cade38934e7a4cf6a39e7cde2905
  - kind: registry
    name: futures-core
    version: 0.3.34
    sha: 92d699e522242e69e3003b94ecc1f960f3a5e015aa7c5d7486e65ad01dd94f5e
  - kind: registry
    name: futures-io
    version: 0.3.34
    sha: 53c0fa8157de1303bfffdaa1cc2a673bfffb60102f76b0ef4441659124373fed
  - kind: registry
    name: futures-task
    version: 0.3.34
    sha: cd417de3d1d015fc3bfd2b1ea46dfc7bab72ef86f1cc7cc9c78e728b34a6d1fd
  - kind: registry
    name: futures-util
    version: 0.3.34
    sha: 0d50a92467f8ba5dd6e3ee5d4bd04d73ab2e4e1c44474a0674821dfce14b79bc
  - kind: registry
    name: generic-array
    version: 0.14.7
    sha: 85649ca51fd72272d7821adaf274ad91c288277713d9c18820d8499a7ff69e9a
  - kind: registry
    name: getrandom
    version: 0.3.4
    sha: 899def5c37c4fd7b2664648c28120ecec138e4d395b459e5ca34f9cce2dd77fd
  - kind: registry
    name: getrandom
    version: 0.4.4
    sha: 5f75376cdd048a779756122d303fbc591883b726d51683b0d6f681990d188f3f
  - kind: registry
    name: gif
    version: 0.14.2
    sha: ee8cfcc411d9adbbaba82fb72661cc1bcca13e8bba98b364e62b2dba8f960159
  - kind: registry
    name: glow
    version: 0.16.0
    sha: c5e5ea60d70410161c8bf5da3fdfeaa1c72ed2c15f8bbb9d19fe3a4fad085f08
  - kind: registry
    name: harfrust
    version: 0.3.2
    sha: 92c020db12c71d8a12a3fe7607873cade3a01a6287e29d540c8723276221b9d8
  - kind: registry
    name: hashbrown
    version: 0.17.2
    sha: 735eaa21a6a5ffb2e84362faaeb90c05ba8e19797ca30428478cb6ea3a4921bc
  - kind: registry
    name: hashify
    version: 0.2.9
    sha: dd1246c0e5493286aeb2dde35b1f4eb9c4ce00e628641210a5e553fc001a1f26
  - kind: registry
    name: heck
    version: 0.5.0
    sha: 2304e00983f87ffb38b55b444b5e3b60a884b5d30c0fca7d82fe33449bbe55ea
  - kind: registry
    name: hermit-abi
    version: 0.5.3
    sha: e17592d60ebacc7d5e169f4663c5f84f9161cc90328abcfe8456f41e4dfcb284
  - kind: registry
    name: hex
    version: 0.4.3
    sha: 7f24254aa9a54b5c858eaee2f5bccdb46aaf0e486a595ed5fd8f86ba55232a70
  - kind: registry
    name: hkdf
    version: 0.12.4
    sha: 7b5f8eb2ad728638ea2c7d47a21db23b7b58a72ed6a38256b8a1849f15fbbdf7
  - kind: registry
    name: hmac
    version: 0.12.1
    sha: 6c49c37c09c17a53d937dfbb742eb3a961d65a994e6bcdcf37e7399d0cc8ab5e
  - kind: registry
    name: iana-time-zone
    version: 0.1.65
    sha: e31bc9ad994ba00e440a8aa5c9ef0ec67d5cb5e5cb0cc7f8b744a35b389cc470
  - kind: registry
    name: iana-time-zone-haiku
    version: 0.1.2
    sha: f31827a206f56af32e590ba56d5d2d085f558508192593743f16b2306495269f
  - kind: registry
    name: image
    version: 0.25.10
    sha: 85ab80394333c02fe689eaf900ab500fbd0c2213da414687ebf995a65d5a6104
  - kind: registry
    name: image-webp
    version: 0.2.5
    sha: 7c8d2831f3eb9706eeac62164959a288f12c047a3c53b353c6c00d5d60eb5c7f
  - kind: registry
    name: imagesize
    version: 0.14.0
    sha: 09e54e57b4c48b40f7aec75635392b12b3421fa26fe8b4332e63138ed278459c
  - kind: registry
    name: indexmap
    version: 2.15.0
    sha: 79f7d9f3c5adb32b20c91a75e49ba642d67cf8a0c3df7432e685f2bfefa14b78
  - kind: registry
    name: inout
    version: 0.1.4
    sha: 879f10e63c20629ecabbb64a8010319738c66a5cd0c29b02d63d272b03751d01
  - kind: registry
    name: is_terminal_polyfill
    version: 1.70.2
    sha: a6cb138bb79a146c1bd460005623e142ef0181e3d0219cb493e02f7d08a35695
  - kind: registry
    name: itoa
    version: 1.0.19
    sha: 3bd1574e617a9a6c1f8f8181bd7e841e1f20e4277607ef28945765188d6284d4
  - kind: registry
    name: jiff
    version: 0.2.46
    sha: 175dc66334db3b9ab9985bf8b61cfed50dc16d20964bb47f9e479adcae984a7f
  - kind: registry
    name: jiff-core
    version: 0.1.8
    sha: e599b80292e597019b8b3e392de3f4bea2959ddfb8c7dff60e035e9e311a2c1b
  - kind: registry
    name: jiff-static
    version: 0.2.46
    sha: c7b1af7547d47354bc438d797e3854601bde8f8d185780c5ba4ab27afa54f1ba
  - kind: registry
    name: jiff-tzdb
    version: 0.1.10
    sha: 0980fca2cc272465bd60e82397607ba9f33add9e48defd77923301bbd03808f2
  - kind: registry
    name: jiff-tzdb-platform
    version: 0.1.3
    sha: 875a5a69ac2bab1a891711cf5eccbec1ce0341ea805560dcd90b7a2e925132e8
  - kind: registry
    name: js-sys
    version: 0.3.108
    sha: 33915f1f0a132c7128a9498205a2a52446ad796544e3e3b95dda059c48b7a849
  - kind: registry
    name: kdl
    version: 4.7.1
    sha: e03e2e96c5926fe761088d66c8c2aee3a4352a2573f4eaca50043ad130af9117
  - kind: registry
    name: kdl
    version: 6.7.1
    sha: 082ddf81b2acd76fe04412655d17befedfff1837db772f8e74c38050d25ed670
  - kind: registry
    name: khronos-egl
    version: 6.0.0
    sha: 6aae1df220ece3c0ada96b8153459b67eebe9ae9212258bb0134ae60416fdf76
  - kind: registry
    name: kurbo
    version: 0.13.2
    sha: d81955189231c3ba88324091588384f55ff31b2b651958892675a852cc0237ed
  - kind: registry
    name: lazy_static
    version: 1.5.1
    sha: 20870f649af7073d53e38067b2a84312175d56ea15217e1b15bc83506ec50afb
  - kind: registry
    name: libc
    version: 0.2.192
    sha: 8cccbe505377e09edd634cc071be482879f2a2c6e8503a71693da34dba924308
  - kind: registry
    name: libloading
    version: 0.8.9
    sha: d7c4b02199fee7c5d21a5ae7d8cfa79a6ef5bb2fc834d6e9058e89c825efdc55
  - kind: registry
    name: libloading
    version: 0.9.1
    sha: a1832accd5a4ca2795ace4d05d15c4039be15b62d3b950eff99746a990e3cc10
  - kind: registry
    name: libm
    version: 0.2.16
    sha: b6d2cec3eae94f9f509c767b45932f1ada8350c4bdb85af2fcab4a3c14807981
  - kind: registry
    name: linebender_resource_handle
    version: 0.1.1
    sha: d4a5ff6bcca6c4867b1c4fd4ef63e4db7436ef363e0ad7531d1558856bae64f4
  - kind: registry
    name: linux-raw-sys
    version: 0.12.1
    sha: 32a66949e030da00e8c7d4434b251670a91556f4144941d37452769c25d58a53
  - kind: registry
    name: log
    version: 0.4.35
    sha: 5d15f86d12da44cd8d4ec3c73984537eb7f4cadcb9776a575a0a8a05ca11005c
  - kind: registry
    name: mail-builder
    version: 1.0.0
    sha: ccbc27cb02a58a311a404769a22f5abf63fe3173b290d80be7c534f9c7023151
  - kind: registry
    name: mail-parser
    version: 0.11.9
    sha: 4ec00bda90c6e645a54506c630c2820cd6b1890cfd2b0a169b50f74b2b8c7c86
  - kind: registry
    name: matchers
    version: 0.2.0
    sha: d1525a2a28c7f4fa0fc98bb91ae755d1e2d1505079e05539e35bc876b5d65ae9
  - kind: registry
    name: material-colors
    version: 0.5.0
    sha: 57a5bf6a9d1cf6319a36cebc589b9a681a6b1c699e162f27c020877783579cc7
  - kind: registry
    name: memchr
    version: 2.8.4
    sha: 4566d79b1fa17cb1520b5ec00f8d8865b2121b8e2e27a6ebbac504f45d86eb36
  - kind: registry
    name: memmap2
    version: 0.9.12
    sha: 6b0ca1155a9ecc25aa12e8313a119f32edf0255fea2f44839c4ac0a12b2ac157
  - kind: registry
    name: memoffset
    version: 0.9.1
    sha: 488016bfae457b036d996092f6cb448677611ce4449e970ceaf42695203f218a
  - kind: registry
    name: miette
    version: 5.10.0
    sha: 59bb584eaeeab6bd0226ccf3509a69d7936d148cf3d036ad350abe35e8c6856e
  - kind: registry
    name: miette
    version: 7.6.0
    sha: 5f98efec8807c63c752b5bd61f862c165c115b0a35685bdcfd9238c7aeb592b7
  - kind: registry
    name: miette-derive
    version: 5.10.0
    sha: 49e7bc1560b95a3c4a25d03de42fe76ca718ab92d1a22a55b9b4cf67b3ae635c
  - kind: registry
    name: minimal-lexical
    version: 0.2.1
    sha: 68354c5c6bd36d73ff3feceb05efa59b6acb7626617f4962be322a825e61f79a
  - kind: registry
    name: miniz_oxide
    version: 0.8.9
    sha: 1fa76a2c86f704bdb222d66965fb3d63269ce38518b83cb0575fca855ebb6316
  - kind: registry
    name: miniz_oxide
    version: 0.9.1
    sha: b63fbc4a50860e98e7b2aa7804ded1db5cbc3aff9193adaff57a6931bf7c4b4c
  - kind: registry
    name: mio
    version: 1.2.6
    sha: 2cdc282e00476816b4c0672d24e3cbf09caf9fef4916d8910fd9ffcefaebdc0b
  - kind: registry
    name: moxcms
    version: 0.8.2
    sha: c43bc72de2af4ccf9054523f29f90a5d5358c7fa55b10cbed92de2208ba71191
  - kind: registry
    name: nom
    version: 7.1.3
    sha: d273983c5a657a70a3e8f2a01329822f3b8c8172b73826411a55751e404a0a4a
  - kind: registry
    name: num-bigint
    version: 0.4.8
    sha: c89e69e7e0f03bea5ef08013795c25018e101932225a656383bd384495ecc367
  - kind: registry
    name: num-integer
    version: 0.1.47
    sha: 7ce2d95d4b3734dc35aa2f45e1aa22cd416814592a4f9d9205e11affd5b8e10b
  - kind: registry
    name: num-traits
    version: 0.2.19
    sha: 071dfc062690e90b734c0b2273ce72ad0ffa95f0c74596bc250dcfd960262841
  - kind: registry
    name: once_cell
    version: 1.21.4
    sha: 9f7c3e4beb33f85d45ae3e3a1792185706c8e16d043238c593331cc7cd313b50
  - kind: registry
    name: once_cell_polyfill
    version: 1.70.2
    sha: 384b8ab6d37215f3c5301a95a4accb5d64aa607f1fcb26a11b5303878451b4fe
  - kind: registry
    name: ordered-stream
    version: 0.2.1
    sha: 7e27344bab6bd370563c941d3bc338c1af8c6b93245abbe4a9a75f7c03a8c41f
  - kind: registry
    name: pam-client2
    version: 0.5.6
    sha: 1b5ccccd7ec3047ba2347dfcff28cd57ba39613da9143c4364038ffb32d82fc3
  - kind: registry
    name: pam-sys2
    version: 1.0.2
    sha: 63e07ea89c210813e1a48fc32cb358ba693aae8ca70163461e22d11f1884bf1d
  - kind: registry
    name: phf
    version: 0.12.1
    sha: 913273894cec178f401a31ec4b656318d95473527be05c0752cc41cdc32be8b7
  - kind: registry
    name: phf_shared
    version: 0.12.1
    sha: 06005508882fb681fd97892ecff4b7fd0fee13ef1aa569f8695dae7ab9099981
  - kind: registry
    name: pico-args
    version: 0.5.0
    sha: 5be167a7af36ee22fe3115051bc51f6e6c7054c9348e28deb4f49bd6f705a315
  - kind: registry
    name: pin-project-lite
    version: 0.2.19
    sha: f120c8d5021b34abd2f2ffd7ee96687cbcd6c54a3e68d86b6169f4a5cd480ffe
  - kind: registry
    name: pkg-config
    version: 0.3.34
    sha: f6b464fbc74e149a392436b17d523f769e057cb6877f6a5c4618bc6f11800548
  - kind: registry
    name: png
    version: 0.17.16
    sha: 82151a2fc869e011c153adc57cf2789ccb8d9906ce52c0b39a6b5697749d7526
  - kind: registry
    name: png
    version: 0.18.1
    sha: 60769b8b31b2a9f263dae2776c37b1b28ae246943cf719eb6946a1db05128a61
  - kind: registry
    name: polling
    version: 3.12.0
    sha: 7ef68681b8567f8908e84dbaf3e0ca8d6200671d9c4b6b791b6ced20341465bb
  - kind: registry
    name: polycool
    version: 0.4.0
    sha: 50596ddc09eb5ad5f75cacd40209568e66df71baf86e1499a0e99c4cff12a5a6
  - kind: registry
    name: portable-atomic
    version: 1.15.0
    sha: 05c8b63e8d9609db387f0324918f81d68fe27748f084ef092fb35954d0539a85
  - kind: registry
    name: portable-atomic-util
    version: 0.2.8
    sha: 10ab3eb7f3becc3a1cbc4f2c6f20267996cfc1a6467a873763411b136a122715
  - kind: registry
    name: proc-macro2
    version: 1.0.113
    sha: 00f528c9ee4b908f08eb962dc889d0131b4f10de6eecd9e83c18fbaee1bef229
  - kind: registry
    name: procfs
    version: 0.18.0
    sha: 25485360a54d6861439d60facef26de713b1e126bf015ec8f98239467a2b82f7
  - kind: registry
    name: procfs-core
    version: 0.18.0
    sha: e6401bf7b6af22f78b563665d15a22e9aef27775b79b149a66ca022468a4e405
  - kind: registry
    name: pxfm
    version: 0.2.4
    sha: 26c301690eb006f320690710c034b16ae9951e083276b5c0adc6dce26be3d1ae
  - kind: registry
    name: qoi
    version: 0.4.1
    sha: 7f6d64c71eb498fe9eae14ce4ec935c555749aef511cca85b5568910d6e48001
  - kind: registry
    name: qrcode
    version: 0.14.1
    sha: d68782463e408eb1e668cf6152704bd856c78c5b6417adaee3203d8f4c1fc9ec
  - kind: registry
    name: quick-error
    version: 2.0.1
    sha: a993555f31e5a609f617c12db6250dedcac1b0a85076912c436e6fc9b2c8e6a3
  - kind: registry
    name: quick-xml
    version: 0.41.0
    sha: e660451e55124f798a69a5af3f49ccfbefbd41910eefd25caf2393e1f3473ec1
  - kind: registry
    name: quote
    version: 1.0.47
    sha: 1fbf4db142a473a8d80c26bbf18454ed458bf8d26c8219c331daecfdbd079001
  - kind: registry
    name: r-efi
    version: 5.3.0
    sha: 69cdb34c158ceb288df11e18b4bd39de994f6657d83847bdffdbd7f346754b0f
  - kind: registry
    name: r-efi
    version: 7.2.0
    sha: 985ede7b27e96936c369ba18787c9178af0ef38d130792fc88e936242a7071c4
  - kind: registry
    name: rangemap
    version: 1.10.0
    sha: 29c02dfcabcb2d496f41c9cdf9d5a33e115455225c68012e1a98f589e04dbffd
  - kind: registry
    name: read-fonts
    version: 0.35.0
    sha: 6717cf23b488adf64b9d711329542ba34de147df262370221940dfabc2c91358
  - kind: registry
    name: read-fonts
    version: 0.47.0
    sha: a39d2f8f681030a7bcbbcf3e8568775ac2393afd51401a2e2133ee89e3953897
  - kind: registry
    name: regex-automata
    version: 0.4.19
    sha: 41d60ef07df457506a0a1a2073112eb4aae5733dbd2813c3da77d1b0fd441158
  - kind: registry
    name: regex-syntax
    version: 0.8.12
    sha: d902046e6a28a1e4c3cab97258a0ce11e994903f01c2d97a9447a0b3df85f4f6
  - kind: registry
    name: resvg
    version: 0.46.0
    sha: b563218631706d614e23059436526d005b50ab5f2d506b55a17eb65c5eb83419
  - kind: registry
    name: rgb
    version: 0.8.53
    sha: 47b34b781b31e5d73e9fbc8689c70551fd1ade9a19e3e28cfec8580a79290cc4
  - kind: registry
    name: roxmltree
    version: 0.21.3
    sha: 4a9cd7b33b8883867a277a43930e18c9ba8a6e0c4950fddc95e4bab50609787a
  - kind: registry
    name: rustc-hash
    version: 1.1.0
    sha: 08d43f7aa6b08d49f382cde6a7982047c3426db949b1424bc4b7ec9ae12c6ce2
  - kind: registry
    name: rustix
    version: 1.1.7
    sha: 78fc28619c8989d5a51b5e9d2aa50debdfbb0ede0659b117f31a1bf800072f51
  - kind: registry
    name: rustversion
    version: 1.0.23
    sha: cf54715a573b99ac80df0bc206da022bcd442c974952c7b9720069370852e21f
  - kind: registry
    name: scoped-tls
    version: 1.0.1
    sha: e1cf6437eb19a8f4a6cc0f7dca544973b0b78843adbfeb3683d1a94a0024a294
  - kind: registry
    name: self_cell
    version: 1.3.0
    sha: 2ab42ca02749e120097e328d91d415325bdf43b1c72c4c8badf37375fe40a813
  - kind: registry
    name: serde
    version: 1.0.230
    sha: 8437a8b4601ee770ce0c773480d21c760ee62f8fd64acfa662c4ab70a984f7a9
  - kind: registry
    name: serde_core
    version: 1.0.230
    sha: 10d1b8f4d9b0d838d1d99669695e4f1624eee663c864b8082bf19e9ee97d9d28
  - kind: registry
    name: serde_derive
    version: 1.0.230
    sha: b0ae7ca74a3d1f19b1f0505dd53c9be96d8f4b54175516764124da7422cfb85e
  - kind: registry
    name: serde_json
    version: 1.0.157
    sha: debc07d7854b58dfc9e9b75c1ed833dbc8fa7e5a1458fc0c7e33d217567eb9cc
  - kind: registry
    name: serde_repr
    version: 0.1.21
    sha: 8d3b1629de253c70a0508c3899572da79ca359fdab27c7920ff00406df418906
  - kind: registry
    name: sha2
    version: 0.10.9
    sha: a7507d819769d01a365ab707794a4084392c824f54a7a6a7862f8c3d0892b283
  - kind: registry
    name: sharded-slab
    version: 0.1.7
    sha: f40ca3c46823713e0d4209592e8d6e826aa57e928f09752619fc696c499637f6
  - kind: registry
    name: shlex
    version: 2.0.1
    sha: f8fadd59c855ef2080decdef8ff161eb6661b86933c9d82e5ba29dc602a55aba
  - kind: registry
    name: signal-hook-registry
    version: 1.4.9
    sha: e8688983a5d291cd2220e0f2823aa7b29a2c221ae7066b5815408ea3a3808a34
  - kind: registry
    name: simd-adler32
    version: 0.3.10
    sha: 3a219298ac11a56ea9a6d2120044824d6f01aeb034955e7af7bc16858527deea
  - kind: registry
    name: simplecss
    version: 0.2.2
    sha: 7a9c6883ca9c3c7c90e888de77b7a5c849c779d25d74a1269b0218b14e8b136c
  - kind: registry
    name: siphasher
    version: 1.0.6
    sha: cec46f711611ccc34f2e73b2c8a1ae785dc993c84467a374c7f9f70cc30acfb5
  - kind: registry
    name: sirocco
    version: 0.4.3
    sha: fe0bb60b4d32f2b470fe03345e9595395ea33f6ae1e41d2b2d83a8d7efe03fab
  - kind: registry
    name: skrifa
    version: 0.37.0
    sha: 8c31071dedf532758ecf3fed987cdb4bd9509f900e026ab684b4ecb81ea49841
  - kind: registry
    name: skrifa
    version: 0.50.0
    sha: e85ba678a6023a063d0a78c8770f1c166674ef46af13523d05eff67430f79dfe
  - kind: registry
    name: slab
    version: 0.4.12
    sha: 0c790de23124f9ab44544d7ac05d60440adc586479ce501c1d6d7da3cd8c9cf5
  - kind: registry
    name: slotmap
    version: 1.1.1
    sha: bdd58c3c93c3d278ca835519292445cb4b0d4dc59ccfdf7ceadaab3f8aeb4038
  - kind: registry
    name: smallvec
    version: 1.16.7
    sha: a45c9b37f353e2af7d6d19bee9af91fb0c46dec0cdf92fa014e882ee916cb56b
  - kind: registry
    name: smithay-client-toolkit
    version: 0.21.1
    sha: 74dc9ee14b0fdcb535f9556141bacac070c994a977d2240ee455d7438a617f00
  - kind: registry
    name: smol_str
    version: 0.2.2
    sha: dd538fb6910ac1099850255cf94a94df6551fbdd602454387d0adb2d1ca6dead
  - kind: registry
    name: socket2
    version: 0.6.7
    sha: 6c82ecb6d3ec0fdcb95f7888314ae961077031c05fb6977ed0f27dab5433f17b
  - kind: registry
    name: stable_deref_trait
    version: 1.2.1
    sha: 6ce2be8dc25455e1f91df71bfa12ad37d7af1092ae736f3a6cd0e37bc7810596
  - kind: registry
    name: strict-num
    version: 0.1.1
    sha: 6637bab7722d379c8b41ba849228d680cc12d0a45ba1fa2b48f2a30577a06731
  - kind: registry
    name: strsim
    version: 0.11.1
    sha: 7da8b5736845d9f2fcb837ea5d9e2628564b3b043a70948a3f0b778838c5fb4f
  - kind: registry
    name: subtle
    version: 2.6.1
    sha: 13c2bddecc57b384dee18652358fb23172facb8a2c51ccc10d74c157bdea3292
  - kind: registry
    name: svg_fmt
    version: 0.4.5
    sha: 0193cc4331cfd2f3d2011ef287590868599a2f33c3e69bc22c1a3d3acf9e02fb
  - kind: registry
    name: svgtypes
    version: 0.16.2
    sha: 9f12b12995e3638c70618c1facb1ce65302f6a6f706b675f07c58a5d7391120e
  - kind: registry
    name: swash
    version: 0.2.11
    sha: e6f621388fa1ef631c2d6e6349da3c850ef3a06df6b8c883b4ae7073046cde8e
  - kind: registry
    name: syn
    version: 2.0.119
    sha: 872831b642d1a07999a962a351ed35b955ea2cfc8f3862091e2a240a84f17297
  - kind: registry
    name: syn
    version: 3.0.12
    sha: b72eeaa69e2cd64084ba427a92c2838858189ee7942021345e2e5cedf20f3ae5
  - kind: registry
    name: synstructure
    version: 0.14.0
    sha: 901704edd0dfe137f1987838ee4f259e4e063c31371bdb423f7ae38ec6f77f02
  - kind: registry
    name: sys-locale
    version: 0.3.2
    sha: 8eab9a99a024a169fe8a903cf9d4a3b3601109bcc13bd9e3c6fff259138626c4
  - kind: registry
    name: taffy
    version: 0.15.1
    sha: 31f7bd2d97198df05186f93a3a3c306845f40e8b3c22bf9279cdd7e5cf5fea7d
  - kind: git
    commit: 1e5ab1d4652a0a401b8fd033f3398ed2b4750b11
    repo: https://github.com/anomalyco/tear
    name: tear-host
    version: 0.1.0
  - kind: git
    commit: 1e5ab1d4652a0a401b8fd033f3398ed2b4750b11
    repo: https://github.com/anomalyco/tear
    name: tear-protocol
    version: 0.1.0
  - kind: registry
    name: tempfile
    version: 3.27.0
    sha: 32497e9a4c7b38532efcdebeef879707aa9f794296a4f0244f6f69e9bc8574bd
  - kind: registry
    name: thiserror
    version: 1.0.69
    sha: b6aaf5339b578ea85b50e080feb250a3e8ae8cfcdff9a461c9ec2904bc923f52
  - kind: registry
    name: thiserror
    version: 2.0.26
    sha: eed097e7ea265c0cc610729d5a2542355ca5767d9611d32047dd348bb81eb622
  - kind: registry
    name: thiserror-impl
    version: 1.0.69
    sha: 4fee6c4efc90059e10f81e6d42c60a18f76588c3d74cb83a0b242a2b6c7504c1
  - kind: registry
    name: thiserror-impl
    version: 2.0.26
    sha: 9123361536d497a5b4cf8fec9ff0206aeeb0279cf109811f238a64a956fa8e16
  - kind: registry
    name: thread_local
    version: 1.1.10
    sha: 1ad99c4c6d32803332c548b1af0540b357b3f5fc0be8f6c6bfe8b2e6ae784070
  - kind: registry
    name: tiny-skia
    version: 0.11.4
    sha: 83d13394d44dae3207b52a326c0c85a8bf87f1541f23b0d143811088497b09ab
  - kind: registry
    name: tiny-skia-path
    version: 0.11.4
    sha: 9c9e7fc0c2e86a30b117d0462aa261b72b7a99b7ebd7deb3a14ceda95c5bdc93
  - kind: registry
    name: tinyvec
    version: 1.13.3
    sha: fd3ca314f692efd6c868f8408f53fe444634a845f96c028b97d35f6a1f79f0ee
  - kind: registry
    name: tokio
    version: 1.55.1
    sha: a24fcb985fb3225094813ef0a31bf46ac93c9cae3c875f0930cf111b55c347ec
  - kind: registry
    name: tokio-macros
    version: 2.7.2
    sha: 78773a2a397f451582ce068015985c33193cf6dea8b74d2a639fe457b2f07b0e
  - kind: registry
    name: toml_datetime
    version: 1.1.3+spec-1.1.0
    sha: 173f25c883cd2176a2d8212155638c0a60d484a9d84546d270866f40f56b6e49
  - kind: registry
    name: toml_edit
    version: 0.25.22+spec-1.1.0
    sha: 6b9e2f174230a9e221833335599d494f42b5888d57ba05bad4ea1eea52708a79
  - kind: registry
    name: toml_parser
    version: 1.1.7+spec-1.1.0
    sha: 0bb28d6e049a9766c3bd91a8326e6179f5b132dec87906bb97018ef7a2f3431a
  - kind: registry
    name: toml_writer
    version: 1.2.0+spec-1.1.0
    sha: 009dbb7700f11c55ef83aebbe4c0e9cf1f1ac0844bd8d6f00dc38f302026e13a
  - kind: registry
    name: tracing
    version: 0.1.45
    sha: 9261c4c33832b1ab2d4467efefbcb48b616461db0bc85dbbb398ef8058d71e77
  - kind: registry
    name: tracing-attributes
    version: 0.1.32
    sha: a1bf18edb3c3149ac77584ae2b04ad490ff938f9acf35a61296cf105509fef64
  - kind: registry
    name: tracing-core
    version: 0.1.37
    sha: 35ce68ad442924d0ecb5b35745e9f6c4acff2825ebb76cfccafacef9eed5315f
  - kind: registry
    name: tracing-subscriber
    version: 0.3.24
    sha: 9e98ad6ef3fc67ef03a0d0907ced80cb96de58862a9bcca4cb7b97405178c213
  - kind: registry
    name: ttf-parser
    version: 0.25.1
    sha: d2df906b07856748fa3f6e0ad0cbaa047052d4a7dd609e231c4f72cee8c36f31
  - kind: registry
    name: typenum
    version: 1.20.1
    sha: b6f5e870be6c3b371b77fe0ee0bafb859fa4964b4404c27de1d380043c4dda20
  - kind: registry
    name: uds_windows
    version: 1.2.1
    sha: f2f6fb2847f6742cd76af783a2a2c49e9375d0a111c7bef6f71cd9e738c72d6e
  - kind: registry
    name: unicode-bidi
    version: 0.3.18
    sha: 5c1cb5db39152898a79168971543b1cb5020dff7fe43c8dc468b0885f5e29df5
  - kind: registry
    name: unicode-ident
    version: 1.0.27
    sha: a2c754d6c33795a1c324727428e5a7dedb5b06195f9890bdbcba760d3e246563
  - kind: registry
    name: unicode-linebreak
    version: 0.1.5
    sha: 3b09c83c3c29d37506a3e260c08c03743a6bb66a9cd432c6934ab501a190571f
  - kind: registry
    name: unicode-script
    version: 0.5.9
    sha: aa04c955db05429d464c74d495c1ee677e1866e783a4c3747f9c0cef7756cabf
  - kind: registry
    name: unicode-segmentation
    version: 1.14.0
    sha: 8d309bcbf7a8c8c9b320728bfe9b8c49c0f177e26fd5bff47528db4cb7df8ddc
  - kind: registry
    name: unicode-width
    version: 0.1.14
    sha: 7dd6e30e90baa6f72411720665d41d89b9a3d039dc45b8faea1ddd07f617f6af
  - kind: registry
    name: usvg
    version: 0.46.0
    sha: e419dff010bb12512b0ae9e3d2f318dfbdf0167fde7eb05465134d4e8756076f
  - kind: registry
    name: utf8parse
    version: 0.2.2
    sha: 06abde3611657adf66d383f00b093d7faecc7fa57071cce2578660c9f1010821
  - kind: registry
    name: uuid
    version: 1.30.0
    sha: 22fba122fa19a06b197404c06a270ca3f71336b6be37e3caacbb1f8060bd844b
  - kind: registry
    name: version_check
    version: 0.9.5
    sha: 0b928f33d975fc6ad9f86c8f283853ad26bdd5b10b7f1542aa2fa15e2289105a
  - kind: registry
    name: wasi
    version: 0.11.1+wasi-snapshot-preview1
    sha: ccf3ec651a847eb01de73ccad15eb7d99f80485de043efb2f370cd654f4ea44b
  - kind: registry
    name: wasip2
    version: 1.0.4+wasi-0.2.12
    sha: b67efb37e106e55ce722a510d6b5f9c17f083e5fc79afc2badeb12cc313d9487
  - kind: registry
    name: wasm-bindgen
    version: 0.2.131
    sha: 18e5f814917065b8ddd19846d13f505774b4a5467eecb0bbe8d4b09212855868
  - kind: registry
    name: wasm-bindgen-macro
    version: 0.2.131
    sha: d872aa2e0562d356030319721e531a8ed7d9a5993665fdbec34164f39b91b1a8
  - kind: registry
    name: wasm-bindgen-macro-support
    version: 0.2.131
    sha: 7ee02243e690d838d8614750216a99a50c90d06273916bfe0fc863c708b95fe1
  - kind: registry
    name: wasm-bindgen-shared
    version: 0.2.131
    sha: dade1fafdb9d96e4fe7a4797eab844745770c213fed7782d44f9315167bc87b4
  - kind: registry
    name: wayland-backend
    version: 0.3.17
    sha: 38a91b4eaddff87b1cd1074985e3713da4af2c49742d1b356b2c01670a67a078
  - kind: registry
    name: wayland-client
    version: 0.31.15
    sha: e3c36a0f861ad76d0901f2800b46321410d9f73f2ea88aac0650d86c32688073
  - kind: registry
    name: wayland-csd-frame
    version: 0.3.0
    sha: 625c5029dbd43d25e6aa9615e88b829a5cad13b2819c4ae129fdbb7c31ab4c7e
  - kind: registry
    name: wayland-cursor
    version: 0.31.14
    sha: 4a52d18780be9b1314328a3de5f930b73d2200112e3849ca6cb11822793fb34d
  - kind: registry
    name: wayland-protocols
    version: 0.32.13
    sha: 23d0c813de3daa2ed6520af85a3bd49b0e722a3078506899aa9686fea58dc4b6
  - kind: registry
    name: wayland-protocols-experimental
    version: 20251230.0.3
    sha: 91c6c3e7178e553d093d46999032bc79aafea9dedd71dd702c8ace7bbc25cf13
  - kind: registry
    name: wayland-protocols-misc
    version: 0.3.12
    sha: 6e9567599ef23e09b8dad6e429e5738d4509dfc46b3b21f32841a304d16b29c8
  - kind: registry
    name: wayland-protocols-wlr
    version: 0.3.12
    sha: eb04e52f7836d7c7976c78ca0250d61e33873c34156a2a1fc9474828ec268234
  - kind: registry
    name: wayland-scanner
    version: 0.31.11
    sha: 338e30461b3a2b67d70eb30a6d89f8e0c93a833e07d2ae89085cd070c4a00ac0
  - kind: registry
    name: wayland-server
    version: 0.31.14
    sha: 0dde9c29be0f723a573977de51ee455bf3dfa03652730a74f9dd3b337e374d75
  - kind: registry
    name: wayland-sys
    version: 0.31.11
    sha: d8eab23fefc9e41f8e841df4a9c707e8a8c4ed26e944ef69297184de2785e3be
  - kind: registry
    name: web-sys
    version: 0.3.108
    sha: 9c9d4be7b2cd23cc3846041f92aad9858065ac34a8c384770c82e5f6a5a2f937
  - kind: registry
    name: weezl
    version: 0.1.12
    sha: a28ac98ddc8b9274cb41bb4d9d4d5c425b6020c50c46f25559911905610b4a88
  - kind: registry
    name: windows-core
    version: 0.62.2
    sha: b8e83a14d34d0623b51dce9581199302a221863196a1dde71a7663a4c2be9deb
  - kind: registry
    name: windows-implement
    version: 0.60.2
    sha: 053e2e040ab57b9dc951b72c264860db7eb3b0200ba345b4e4c3b14f67855ddf
  - kind: registry
    name: windows-interface
    version: 0.59.3
    sha: 3f316c4a2570ba26bbec722032c4099d8c8bc095efccdc15688708623367e358
  - kind: registry
    name: windows-link
    version: 0.101.0
    sha: f4e57b2aae53a240c62b65069a63eaf8d5fa747f5d0d8e670c5210a98847bce4
  - kind: registry
    name: windows-link
    version: 0.2.1
    sha: f0805222e57f7521d6a62e36fa9163bc891acd422f971defe97d64e70d0a4fe5
  - kind: registry
    name: windows-result
    version: 0.4.1
    sha: 7781fa89eaf60850ac3d2da7af8e5242a5ea78d1a11c49bf2910bb5a73853eb5
  - kind: registry
    name: windows-strings
    version: 0.5.1
    sha: 7837d08f69c77cf6b07689544538e017c1bfcf57e34b4c0ff58e6c2cd3b37091
  - kind: registry
    name: windows-sys
    version: 0.101.0
    sha: eed2df9f5f458664c87437f6758f0d93085b06433bf66b2b84c23c19f3d2012c
  - kind: registry
    name: windows-sys
    version: 0.61.2
    sha: ae137229bcbd6cdf0f7b80a31df61766145077ddf49416a728b02cb3921ff3fc
  - kind: registry
    name: winnow
    version: 0.7.15
    sha: df79d97927682d2fd8adb29682d1140b343be4ac0f08fd68b7765d9c059d3945
  - kind: registry
    name: winnow
    version: 1.0.5
    sha: 8c3b93199df0ab874cdf0c6a94f0a0dc3423fe41f1cafb62b8bd7b1deb277aef
  - kind: registry
    name: wit-bindgen
    version: 0.57.1
    sha: 1ebf944e87a7c253233ad6766e082e3cd714b5d03812acc24c318f549614536e
  - kind: registry
    name: xcursor
    version: 0.3.12
    sha: 083a6e8d274c0502e7dc9b37f9bc26fdaf666efc9002c38815ea50d19a179aac
  - kind: registry
    name: xkbcommon
    version: 0.8.0
    sha: 8d66ca9352cbd4eecbbc40871d8a11b4ac8107cfc528a6e14d7c19c69d0e1ac9
  - kind: registry
    name: xkeysym
    version: 0.2.1
    sha: b9cc00251562a284751c9973bace760d86c0276c471b4be569fe6b068ee97a56
  - kind: registry
    name: xmlwriter
    version: 0.1.0
    sha: ec7a2a501ed189703dba8b08142f057e887dfc4b2cc4db2d343ac6376ba3e0b9
  - kind: registry
    name: yazi
    version: 0.2.2
    sha: ac366ea532fa8ee6a992cec9dea525b1dc284e69702f36c2ab5fbebadc81ec86
  - kind: registry
    name: yoke
    version: 0.8.4
    sha: 417ef3fcf6c300b7dbd25c85531a746931c02ad536f3cf4786ed1e88223340b3
  - kind: registry
    name: yoke-derive
    version: 0.8.4
    sha: ec8ebde2db3681e8c9980cc27822030e68752690ddfa9473e739aeb4dbde6d71
  - kind: registry
    name: zbus
    version: 6.9.0
    sha: e4adc72f1c326825fe21d3f56b348c70f0c300910f33154204b9b661f0803142
  - kind: registry
    name: zbus_macros
    version: 6.9.0
    sha: 20a1d9475002d1c9c4384c132dc115c530a26780472885d271202e1c7366e375
  - kind: registry
    name: zbus_utils
    version: 6.2.0
    sha: 7b180774785a9d3ae6695dbf0d0baac91eb4facef62f7be0007d3e3965d86fc6
  - kind: registry
    name: zcheapstr
    version: 1.4.0
    sha: 2da34e7164b75d803c3197b86e6cf61b874106fbd472c5082575a8bc5fbd0907
  - kind: registry
    name: zeno
    version: 0.3.3
    sha: 6df3dc4292935e51816d896edcd52aa30bc297907c26167fec31e2b0c6a32524
  - kind: registry
    name: zerocopy
    version: 0.8.66
    sha: cba8a86aee14fc8cc6c208af60854b3d4ab7185a9a369a12c648faa2716ff42a
  - kind: registry
    name: zerocopy-derive
    version: 0.8.66
    sha: f89bca3b96ceb3cfcb4572790402f977442270d252b9a8504ebc258760c55f94
  - kind: registry
    name: zerofrom
    version: 0.1.8
    sha: 0ec05a11813ea801ff6d75110ad09cd0824ddba17dfe17128ea0d5f68e6c5272
  - kind: registry
    name: zerofrom-derive
    version: 0.1.8
    sha: f75b4683f6c7f45248d4d64056a24298c6281e0993356d7d1b4a1a962ef10d4a
  - kind: registry
    name: zlib-rs
    version: 0.6.10
    sha: 7e4ed0bf7436019eef56a2c8f4a7a7b420b63852ef94040b93a82877682feb14
  - kind: registry
    name: zmij
    version: 1.0.23
    sha: 29666d0abbfad1e3dc4dcf6144730dd3a3ab225bbbdac83319345b1b44ccfc1b
  - kind: registry
    name: zocket
    version: 0.2.2
    sha: 17f93525a9098423fbb5e6106aec63a65c00ef72ead7e25b8c494b68ba6ce66c
  - kind: registry
    name: zruntime
    version: 0.2.5
    sha: 48c0667dd8e1db295f4b839a567215743351653ab1668026f47bf8ebc848eb23
  - kind: registry
    name: zune-core
    version: 0.5.6
    sha: 7a0c9618cb48dd637f299644aee840956c4e0a4c758e53740bed4f0a780c595a
  - kind: registry
    name: zune-jpeg
    version: 0.5.19
    sha: e39092388c778273591853da532df6a144145767ed5e4f7ab7c909e1bd59ca15
build-depends:
- freedesktop-sdk.bst:components/rust.bst
- freedesktop-sdk.bst:components/pkg-config.bst
- freedesktop-sdk.bst:public-stacks/buildsystem-make.bst
- freedesktop-sdk.bst:bootstrap/sed.bst

depends:
- freedesktop-sdk.bst:public-stacks/runtime-minimal.bst
- freedesktop-sdk.bst:components/libxkbcommon.bst
- freedesktop-sdk.bst:components/linux-pam.bst

variables:
  strip-binaries: ""

environment:
  RUSTFLAGS: '%{rust_target_flags} -C target-cpu=x86-64-v3'
  CARGO_PROFILE_RELEASE_LTO: thin

config:
  build-commands:
  - cargo build --release --frozen --offline -p triton

  install-commands:
  - install -Dm755 target/release/triton "%{install-root}%{bindir}/triton"
  - |
    unit="%{install-root}%{indep-libdir}/systemd/user/triton.service"
    install -Dm644 dist/triton.service "$unit"
    sed -i 's|@bindir@|%{bindir}|g' "$unit"
  - |
    for app in org.triton.Settings org.triton.SystemMonitor; do
      desktop="%{install-root}%{datadir}/applications/$app.desktop"
      install -Dm644 "dist/$app.desktop" "$desktop"
      sed -i 's|@bindir@|%{bindir}|g' "$desktop"
      install -Dm644 "dist/$app.svg" "%{install-root}%{datadir}/icons/hicolor/scalable/apps/$app.svg"
    done
  - |
    greeter="%{install-root}%{sysconfdir}/greetd/triton-niri.kdl"
    install -Dm644 dist/greetd/niri.kdl "$greeter"
    sed -i 's|@bindir@|%{bindir}|g' "$greeter"
  - install -Dm755 dist/greetd/session.sh "%{install-root}%{bindir}/triton-greeter-session"
  - install -Dm644 LICENSE "%{install-root}%{datadir}/licenses/triton/LICENSE"
  - |
    # Triton seeds niri with its own defaults and enables its user service.
    target/release/triton init --root "%{install-root}" --prefix "%{prefix}"
    test -s "%{install-root}%{sysconfdir}/skel/.config/niri/triton/binds.kdl"
    test -L "%{install-root}%{sysconfdir}/systemd/user/niri.service.wants/triton.service"
  - "%{install-extra}"
