#!/usr/bin/env bash
# The body of tools/test-rtw8703b-cck-pd-kernel.sh, run inside debian:trixie.
set -euo pipefail

base=28924df2a08f440c73991b83028032c901de2ae4
patches=/p/kernel/mainline
here=/p/tools/rtw8703b-cck-pd-kunit
rtw=drivers/net/wireless/realtek/rtw88

apt-get update -qq
DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
	ca-certificates bc bison flex gcc gcc-arm-linux-gnueabihf git libc6-dev \
	libssl-dev make perl python3 qemu-system-arm >/dev/null

mkdir /work
cd /work
git init -q linux
cd linux
git remote add origin https://github.com/torvalds/linux.git
git fetch -q --depth 1 origin "$base"
git checkout -q FETCH_HEAD
git apply "$patches"/0018-* "$patches"/0019-* "$patches"/experimental/0020-* "$patches"/experimental/0021-*

cp "$here/rtw8703b_cck_pd_kunit.c" "$rtw/"
echo 'obj-y += rtw8703b_cck_pd_kunit.o' >>"$rtw/Makefile"
printf '\nvoid rtw_phy_cck_pd_kunit(struct rtw_dev *rtwdev)\n{\n\trtw_phy_cck_pd(rtwdev);\n}\n' \
	>>"$rtw/phy.c"

kunit() {
	python3 tools/testing/kunit/kunit.py run --arch=arm \
		--cross_compile=arm-linux-gnueabihf- --kunitconfig="$here/kunitconfig" \
		--build_dir=/work/out --jobs="$(nproc)" --timeout=120 2>&1
}

kunit
kunit | grep -q '\[PASSED\] rtw8703b_cck_pd'

# name, file, sed expression, the test case that has to report the breakage.
mutate() {
	local name=$1 file=$2 expression=$3 expected=$4 output

	cp "$file" /work/original
	sed -i "$expression" "$file"
	if cmp -s "$file" /work/original; then
		echo "mutation changed nothing: $name" >&2
		exit 1
	fi
	output=$(kunit || true)
	cp /work/original "$file"
	if ! grep -q "\[FAILED\] $expected" <<<"$output"; then
		echo "mutation not caught by $expected: $name" >&2
		echo "$output" >&2
		exit 1
	fi
	echo "caught by $expected: $name"
}

mutate 'skip the policy on the external LNA flag' "$rtw/rtw8703b.c" \
	'/u8 rssi = dm_info->min_rssi;/a\\n\tif (rtwdev->efuse.ext_lna_2g)\n\t\treturn CCK_PD_LV_MAX;' \
	external_lna_changes_nothing
mutate 'phy.c ignores the cck_pd_lv hook' "$rtw/phy.c" \
	'/if (rtwdev->chip->ops->cck_pd_lv)/,+1d' policy_through_chip_ops
mutate '8703b does not register cck_pd_lv' "$rtw/rtw8703b.c" \
	'/\.cck_pd_lv\t*= rtw8703b_cck_pd_lv,/d' policy_through_chip_ops
mutate 'phy_set_param leaves level 0 recorded' "$rtw/rtw8703b.c" \
	'/cck_pd_lv\[RTW_CHANNEL_WIDTH_20\]\[RF_PATH_A\] = CCK_PD_LV1;/d' interface_restart
mutate 'phy_set_param leaves the average reset' "$rtw/rtw8703b.c" \
	'/rtwdev->dm_info.cck_fa_avg = 0;/d' interface_restart

echo 'ok: KUnit passes on the patched driver; 5 mutations caught'
