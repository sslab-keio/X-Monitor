let
  nixpkgs = fetchTarball "https://github.com/NixOS/nixpkgs/tarball/nixos-24.05";
  pkgs = import nixpkgs { config = {}; overlays = []; };
in
pkgs.mkShellNoCC {
        name = "nesting_overlayfs";
        packages = with pkgs; [
                        gcc11
                        bc
                        cpio
                        nasm
                        flex
                        bison
                        ncurses
                        coreboot-toolchain.x64
                        libossp_uuid
                        python3
                        ninja
                        pkg-config
                        glib
                        meson
                        pixman
                        openssl
                        elfutils
                        dpkg
                        # for perf build
                        automake
                        libpfm
                        libsystemtap
                        slang
                        python311Packages.setuptools
                        perl
                        xz
                        libcap
                        numactl
                        babeltrace
                        zstd
                        libunwind
                        libtraceevent
                        openjdk17-bootstrap
                        libbfd
                        libllvm
                        attr
                        neovim
                        fzf
                        ripgrep
        ];
        hardeningDisable = [ "format" ];
        LC_CTYPE = "C.utf8";
        LC_ALL = "C.utf8";
        LANGUAGE = "C.utf8";
        LANG = "C.utf8";
}
