package org.mid4x10.bleprobe;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.bluetooth.le.ScanFilter;
import android.bluetooth.le.ScanRecord;
import android.bluetooth.le.ScanResult;
import android.bluetooth.le.ScanSettings;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.Process;
import android.util.Log;
import java.util.Collections;
import java.util.List;

/** Disposable VM only. No caller-supplied parameters and no device data in logs. */
public final class Probe extends Activity {
    private static final String TAG = "MidBleProbe";
    private final Handler main = new Handler(Looper.getMainLooper());
    private BluetoothAdapter adapter;
    private BluetoothLeScanner scanner;
    private ScanFilter filter;
    private boolean done, scanning;

    private final ScanCallback callback = new ScanCallback() {
        @Override public void onScanFailed(int code) {
            end("callback");
        }

        @Override public void onBatchScanResults(List<ScanResult> results) {
            end("batch");
        }

        @Override public void onScanResult(int type, ScanResult result) {
            if (done) return;
            try {
                if (!scanning || type != ScanSettings.CALLBACK_TYPE_ALL_MATCHES || result == null
                        || !result.isLegacy() || result.isConnectable()
                        || result.getDataStatus() != ScanResult.DATA_COMPLETE || !filter.matches(result)) {
                    end("filter");
                    return;
                }
                BluetoothDevice device = result.getDevice();
                ScanRecord ad = result.getScanRecord();
                if (device == null || ad == null || !Beacon.matches(device.getAddress(),
                        device.getAddressType() == BluetoothDevice.ADDRESS_TYPE_RANDOM,
                        ad.getDeviceName(), result.getRssi(),
                        ad.getManufacturerSpecificData(Beacon.COMPANY), ad.getBytes())) {
                    end("record");
                    return;
                }
                Log.i(TAG, "MATCH");
                end(null);
            } catch (RuntimeException error) {
                end("result");
            }
        }
    };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        Log.i(TAG, "START");
        if (Build.VERSION.SDK_INT != 37 || Process.is64Bit()
                || !"armeabi-v7a".equals(Build.SUPPORTED_ABIS[0])) {
            end("runtime");
            return;
        }
        if (checkSelfPermission(Manifest.permission.BLUETOOTH_SCAN) != PackageManager.PERMISSION_GRANTED) {
            end("permission");
            return;
        }
        Log.i(TAG, "PERMISSIONS");
        main.postDelayed(() -> end(scanning ? "timeout" : "adapter"), 300000);
        startWhenReady();
    }

    private void startWhenReady() {
        if (done) return;
        try {
            BluetoothManager manager = getSystemService(BluetoothManager.class);
            adapter = manager == null ? null : manager.getAdapter();
            if (adapter == null || !adapter.isEnabled() || (scanner = adapter.getBluetoothLeScanner()) == null) {
                main.postDelayed(this::startWhenReady, 1000);
                return;
            }
            Log.i(TAG, "ADAPTER_ON");
            filter = new ScanFilter.Builder().setDeviceName(Beacon.NAME)
                    .setManufacturerData(Beacon.COMPANY, Beacon.payload()).build();
            ScanSettings settings = new ScanSettings.Builder().setLegacy(true)
                    .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
                    .setCallbackType(ScanSettings.CALLBACK_TYPE_ALL_MATCHES).build();
            scanning = true;
            scanner.startScan(Collections.singletonList(filter), settings, callback);
            Log.i(TAG, "SCAN_STARTED");
        } catch (RuntimeException | LinkageError error) {
            end("start");
        }
    }

    private void end(String failure) {
        if (done) return;
        done = true;
        main.removeCallbacksAndMessages(null);
        if (scanning) {
            scanning = false;
            try {
                scanner.stopScan(callback);
                if (failure == null && !adapter.isEnabled()) failure = "adapter";
                if (failure == null) Log.i(TAG, "SCAN_STOPPED");
            } catch (RuntimeException | LinkageError error) {
                failure = "stop";
            }
        }
        // Public stopScan returns void. Correlate with LE Scan Disable at VHCI.
        Log.i(TAG, failure == null ? "PASS BLE_SCAN_FILTER" : "FAIL " + failure);
        if (!isFinishing() && !isDestroyed()) finish();
    }

    @Override protected void onDestroy() {
        end("interrupted");
        super.onDestroy();
    }
}
