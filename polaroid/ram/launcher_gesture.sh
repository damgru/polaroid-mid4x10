exec >/data/local/tmp/gesture.txt 2>&1 || exit 1
capture() {
    dumpsys -t 90 activity top >/data/local/tmp/gesture-"$1".txt || exit 1
    grep -E 'ACTIVITY |mCurrentStableState:|mState:|isInTransition:|mWorkspaceLoading=' /data/local/tmp/gesture-"$1".txt
}
capture before
echo swipe
input touchscreen swipe 512 490 512 80 350 || exit 1
sleep 30
capture apps
echo back
input keyevent BACK || exit 1
sleep 30
capture return
echo done
