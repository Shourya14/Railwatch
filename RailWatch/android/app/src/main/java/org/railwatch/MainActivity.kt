package org.railwatch

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.text.InputType
import android.widget.*
import androidx.activity.ComponentActivity
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch
import java.util.UUID

class MainActivity : ComponentActivity() {
    private lateinit var status: TextView
    private lateinit var fields: Map<String, EditText>
    private lateinit var mock: Switch
    private lateinit var ble: Switch
    private val permissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        if (required().all(::allowed)) start()
        else Toast.makeText(this, "Camera, location and applicable Bluetooth permission are required.", Toast.LENGTH_LONG).show()
    }
    private fun allowed(permission: String) =
        ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED
    private fun required() = buildList {
        add(Manifest.permission.CAMERA)
        add(Manifest.permission.ACCESS_COARSE_LOCATION)
        if (!mock.isChecked && Build.VERSION.SDK_INT >= 31) add(Manifest.permission.BLUETOOTH_CONNECT)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val preferences = getSharedPreferences("settings", MODE_PRIVATE)
        val column = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 44, 32, 32)
        }
        val scroll = ScrollView(this).apply { addView(column) }
        setContentView(scroll)
        column.addView(TextView(this).apply { text = "RailWatch · Simulation"; textSize = 28f })
        val eventPanel = TextView(this).apply { textSize = 18f }
        val photoStatus = TextView(this).apply {
            textSize = 18f
            accessibilityLiveRegion = android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE
        }
        val cameraLabel = TextView(this)
        val preview = ImageView(this).apply {
            scaleType = ImageView.ScaleType.FIT_CENTER
            setBackgroundColor(android.graphics.Color.BLACK)
            contentDescription = "Live rear camera preview"
        }
        column.addView(eventPanel)
        column.addView(photoStatus)
        column.addView(cameraLabel)
        column.addView(preview, LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT, (220 * resources.displayMetrics.density).toInt()
        ))
        lifecycleScope.launch {
            repeatOnLifecycle(androidx.lifecycle.Lifecycle.State.STARTED) {
                launch {
                    InspectionService.eventDisplay.collect {
                        eventPanel.text = it.orEmpty()
                        if (it != null) scroll.smoothScrollTo(0, 0)
                    }
                }
                launch { InspectionService.captureStatus.collect { photoStatus.text = it } }
                launch { InspectionService.cameraView.collect { cameraLabel.text = it } }
                launch { InspectionService.previewFrame.collect { preview.setImageBitmap(it) } }
            }
        }
        fields = listOf("Server URL" to "http://10.0.2.2:8000", "API key" to "",
            "Device ID" to ("car-" + UUID.randomUUID().toString().take(8)),
            "Track segment" to "North Line", "Kilometre" to "12.4",
            "Paired HC-05 MAC" to "").associate { (label, default) ->
            column.addView(TextView(this).apply { text = label })
            val input = EditText(this).apply {
                setSingleLine()
                if (label == "API key") inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                setText(preferences.getString(label, default))
            }
            column.addView(input)
            label to input
        }
        mock = Switch(this).apply { text = "Mock mode"; isChecked = preferences.getBoolean("mock", true) }
        column.addView(mock)
        ble = Switch(this).apply {
            text = "BLE module (FFE0/FFE1)"
            isChecked = preferences.getBoolean("ble", false)
        }
        column.addView(ble)
        button(column, "Start or apply settings") {
            val wanted = required().toMutableList()
            wanted.add(Manifest.permission.ACCESS_FINE_LOCATION)
            if (Build.VERSION.SDK_INT >= 33) wanted.add(Manifest.permission.POST_NOTIFICATIONS)
            if (wanted.any { !allowed(it) }) permissions.launch(wanted.toTypedArray()) else start()
        }
        button(column, "Stop inspection") { stopService(Intent(this, InspectionService::class.java)) }
        Protocol.sensors.forEach { sensor ->
            button(column, "Mock ${sensor.replace('_', ' ')}") { InspectionService.mockEvent(sensor) }
        }
        button(column, "Retry queued uploads") {
            lifecycleScope.launch { Queue.get(this@MainActivity).events().retryAll() }
        }
        status = TextView(this).apply { textSize = 16f }
        column.addView(status)
        lifecycleScope.launch {
            InspectionService.status.combine(Queue.get(this@MainActivity).events().observe()) { state, queue ->
                "$state\nQueued: ${queue.size}\n" +
                    queue.take(8).joinToString("\n") { "${it.sensor} · ${it.failure ?: "pending"}" }
            }.collect { status.text = it }
        }
    }

    private fun button(column: LinearLayout, label: String, action: () -> Unit) {
        column.addView(Button(this).apply { text = label; setOnClickListener { action() } })
    }

    private fun start() {
        val values = fields.mapValues { it.value.text.toString().trim() }
        val requiredFields = listOf("Server URL", "API key", "Device ID", "Track segment")
        val km = values.getValue("Kilometre").toDoubleOrNull()
        if (requiredFields.any { values.getValue(it).isBlank() } || km == null || km !in 0.0..100000.0 ||
            (!mock.isChecked && !android.bluetooth.BluetoothAdapter.checkBluetoothAddress(values["Paired HC-05 MAC"]))) {
            Toast.makeText(this, "Check the server, API key, segment, kilometre and paired MAC.", Toast.LENGTH_LONG).show()
            return
        }
        val settings = getSharedPreferences("settings", MODE_PRIVATE).edit()
        values.forEach { (name, value) -> settings.putString(name, value) }
        settings.putBoolean("mock", mock.isChecked).putBoolean("ble", ble.isChecked).apply()
        ContextCompat.startForegroundService(this, Intent(this, InspectionService::class.java))
    }
}
