#!/bin/bash
# Build the app_process diagnostic with the matching Android 17 platform classes.
set -eu
umask 077
here=$(dirname "$(realpath "$0")")
aosp=$(realpath "$1")
out=$(realpath "$2")
work=$(realpath -m "$3")
case "$work/" in
    "$(realpath "$here/../..")/"*|"$aosp/"*|"$out/"*) exit 1 ;;
esac
mkdir "$work"
jdk="$aosp/prebuilts/jdk/jdk21/linux-x86/bin"
framework="$out/soong/.intermediates/frameworks/base/framework-minus-apex/android_common/combined/framework.jar"
"$jdk/javac" -J-XX:ActiveProcessorCount=1 -Xlint:-options --release 8 -cp "$framework" -d "$work" "$here/MediaQuota.java"
"$jdk/java" -XX:ActiveProcessorCount=1 -Xmx512m -cp "$out/host/linux-x86/framework/d8.jar" \
    com.android.tools.r8.D8 --min-api 35 --output "$work/media-quota.jar" "$work/MediaQuota.class"
