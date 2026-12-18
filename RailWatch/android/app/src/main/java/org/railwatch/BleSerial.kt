package org.railwatch

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothGatt
import android.bluetooth.BluetoothGattCallback
import android.bluetooth.BluetoothGattCharacteristic
import android.bluetooth.BluetoothGattDescriptor
import android.bluetooth.BluetoothProfile
import android.bluetooth.BluetoothStatusCodes
import android.content.Context
import android.os.Build
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withTimeoutOrNull
import java.util.UUID

private val serialService = UUID.fromString("0000ffe0-0000-1000-8000-00805f9b34fb")
private val serialNotifications = UUID.fromString("0000ffe1-0000-1000-8000-00805f9b34fb")
private val notificationConfig = UUID.fromString("00002902-0000-1000-8000-00805f9b34fb")

// Nearby devices permission is checked before InspectionService starts.
@SuppressLint("MissingPermission")
internal suspend fun bleLoop(
    context: Context,
    adapter: BluetoothAdapter,
    mac: String,
    onLine: (String) -> Unit,
    onDisconnect: () -> Unit,
) {
    while (currentCoroutineContext().isActive) {
        val ready = CompletableDeferred<Boolean>()
        val disconnected = CompletableDeferred<Unit>()
        val line = StringBuilder()
        var overflow = false

        fun receive(bytes: ByteArray) {
            if (disconnected.isCompleted) return
            for (byte in bytes) {
                when {
                    byte == 10.toByte() -> {
                        if (!overflow) onLine(line.toString())
                        line.clear()
                        overflow = false
                    }
                    line.length < 160 -> line.append((byte.toInt() and 255).toChar())
                    else -> overflow = true
                }
            }
        }

        val callback = object : BluetoothGattCallback() {
            override fun onConnectionStateChange(gatt: BluetoothGatt, status: Int, newState: Int) {
                if (status != BluetoothGatt.GATT_SUCCESS || newState == BluetoothProfile.STATE_DISCONNECTED) {
                    disconnected.complete(Unit)
                    ready.complete(false)
                } else if (newState == BluetoothProfile.STATE_CONNECTED) {
                    if (!gatt.discoverServices()) ready.complete(false)
                }
            }

            override fun onServicesDiscovered(gatt: BluetoothGatt, status: Int) {
                val characteristic = gatt.getService(serialService)?.getCharacteristic(serialNotifications)
                val descriptor = characteristic?.getDescriptor(notificationConfig)
                if (status != BluetoothGatt.GATT_SUCCESS || characteristic == null || descriptor == null ||
                    !gatt.setCharacteristicNotification(characteristic, true)) {
                    ready.complete(false)
                    return
                }
                if (!enableNotifications(gatt, descriptor)) ready.complete(false)
            }

            override fun onDescriptorWrite(gatt: BluetoothGatt, descriptor: BluetoothGattDescriptor, status: Int) {
                if (descriptor.uuid == notificationConfig) ready.complete(status == BluetoothGatt.GATT_SUCCESS)
            }

            override fun onCharacteristicChanged(
                gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic, value: ByteArray
            ) {
                if (characteristic.uuid == serialNotifications) receive(value)
            }

            @Suppress("DEPRECATION", "OVERRIDE_DEPRECATION")
            override fun onCharacteristicChanged(gatt: BluetoothGatt, characteristic: BluetoothGattCharacteristic) {
                if (Build.VERSION.SDK_INT < 33 && characteristic.uuid == serialNotifications) {
                    characteristic.value?.let(::receive)
                }
            }
        }

        var gatt: BluetoothGatt? = null
        try {
            gatt = adapter.getRemoteDevice(mac).connectGatt(context, false, callback, BluetoothDevice.TRANSPORT_LE)
            if (gatt != null && withTimeoutOrNull(12000) { ready.await() } == true) disconnected.await()
        } catch (_: SecurityException) {
            InspectionService.status.value = "Allow Nearby devices for RailWatch"
            return
        } finally {
            disconnected.complete(Unit)
            runCatching { gatt?.close() }
            onDisconnect()
        }
        delay(3000)
    }
}

@SuppressLint("MissingPermission")
@Suppress("DEPRECATION")
private fun enableNotifications(gatt: BluetoothGatt, descriptor: BluetoothGattDescriptor): Boolean {
    val value = BluetoothGattDescriptor.ENABLE_NOTIFICATION_VALUE
    if (Build.VERSION.SDK_INT >= 33) {
        return gatt.writeDescriptor(descriptor, value) == BluetoothStatusCodes.SUCCESS
    }
    descriptor.value = value
    return gatt.writeDescriptor(descriptor)
}
