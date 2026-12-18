package org.railwatch

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.bluetooth.BluetoothManager
import android.bluetooth.BluetoothSocket
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Matrix
import android.content.pm.ServiceInfo
import android.location.Location
import android.os.Build
import android.os.IBinder
import android.os.SystemClock
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.core.content.ContextCompat
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import com.google.android.gms.location.LocationServices
import com.google.android.gms.location.Priority
import com.google.android.gms.tasks.CancellationTokenSource
import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.tasks.await
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.asRequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.File
import java.io.IOException
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

class InspectionService : LifecycleService() {
    companion object {
        val status = MutableStateFlow("Inspection stopped")
        val previewFrame = MutableStateFlow<Bitmap?>(null)
        val cameraView = MutableStateFlow("Camera preview starts with inspection")
        val eventDisplay = MutableStateFlow<String?>(null)
        val captureStatus = MutableStateFlow("")
        private var mockInput: Channel<Frame>? = null
        /** Frame closest to this long before the event arrived is attached (Bluetooth and debounce delay). */
        private const val LEAD_MS = 250L
        private const val FRAME_INTERVAL_MS = 200L
        fun mockEvent(sensor: String) { mockInput?.trySend(Frame(sensor, null)) }
    }
    /** Rolling buffer of recent preview frames so an event can be paired with a picture from just before it arrived. */
    private class FrameRing(private val size: Int) {
        private val frames = ArrayDeque<Pair<Long, ByteArray>>()
        @Synchronized fun add(time: Long, jpeg: ByteArray) {
            frames.addLast(time to jpeg)
            while (frames.size > size) frames.removeFirst()
        }
        @Synchronized fun pick(target: Long): ByteArray? =
            (frames.lastOrNull { it.first <= target } ?: frames.lastOrNull())?.second
        @Synchronized fun clear() = frames.clear()
    }
    private val ring = FrameRing(8)
    private val analysisExecutor = Executors.newSingleThreadExecutor()
    private var lastFrame = 0L
    private val analyzer = ImageAnalysis.Analyzer { image ->
        try {
            val now = System.currentTimeMillis()
            if (now - lastFrame >= FRAME_INTERVAL_MS) {
                lastFrame = now
                var bitmap = image.toBitmap()
                val rotation = image.imageInfo.rotationDegrees
                if (rotation != 0) bitmap = Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height,
                    Matrix().apply { postRotate(rotation.toFloat()) }, true)
                val out = ByteArrayOutputStream()
                bitmap.compress(Bitmap.CompressFormat.JPEG, 80, out)
                ring.add(now, out.toByteArray())
                previewFrame.value = bitmap
            }
        } catch (_: Exception) {
            // A dropped preview frame only reduces evidence; the post-event photo is still taken.
        } finally { image.close() }
    }
    private val http = OkHttpClient.Builder().callTimeout(12, TimeUnit.SECONDS).build()
    private val events by lazy { Queue.get(this).events() }
    private val settings by lazy { getSharedPreferences("settings", MODE_PRIVATE) }
    private val cameraProvider by lazy { ProcessCameraProvider.getInstance(this) }
    @Volatile private var socket: BluetoothSocket? = null
    @Volatile private var controllerPulse: Long? = null
    @Volatile private var latestReadings: Pair<Long, String>? = null
    private var running: Job? = null
    private var intake: Channel<Frame>? = null

    override fun onBind(intent: Intent): IBinder? = super.onBind(intent)

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        val mock = settings.getBoolean("mock", true)
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(NotificationChannel("inspection", "Inspection", NotificationManager.IMPORTANCE_LOW))
        val notification = Notification.Builder(this, "inspection")
            .setContentTitle("RailWatch inspection")
            .setContentText(if (mock) "Mock sensor mode" else "Bluetooth sensor mode")
            .setSmallIcon(android.R.drawable.ic_menu_camera).setOngoing(true).build()
        if (Build.VERSION.SDK_INT >= 30) {
            val types = ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA or ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
            startForeground(1, notification, if (mock) types else types or ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        } else startForeground(1, notification)
        socket?.closeQuietly()
        intake?.close()
        running?.cancel()
        val previous = running
        val feed = Channel<Frame>(Channel.UNLIMITED)
        intake = feed
        mockInput = if (mock) feed else null
        controllerPulse = null
        running = lifecycleScope.launch {
            previous?.join()
            events.recover()
            val config = Config(setting("Server URL").trimEnd('/'), setting("API key"), setting("Device ID"),
                setting("Track segment"), setting("Kilometre"), setting("Paired HC-05 MAC"))
            val provider = withTimeoutOrNull(5000) { awaitCamera() }
            ring.clear()
            previewFrame.value = null
            latestReadings = null
            eventDisplay.value = null
            captureStatus.value = ""
            cameraView.value = "Starting rear camera…"
            val camera = runCatching {
                val capture = ImageCapture.Builder().setTargetResolution(android.util.Size(1280, 720)).build()
                val analysis = ImageAnalysis.Builder().setTargetResolution(android.util.Size(960, 540))
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST).build()
                    .also { it.setAnalyzer(analysisExecutor, analyzer) }
                val cameraProvider = provider ?: return@runCatching null
                cameraProvider.unbindAll()
                val cameraWithPreview = runCatching {
                    cameraProvider.bindToLifecycle(this@InspectionService, CameraSelector.DEFAULT_BACK_CAMERA, capture, analysis)
                }.getOrNull()
                val rearCamera = cameraWithPreview ?: run {
                    cameraProvider.unbindAll()
                    cameraProvider.bindToLifecycle(this@InspectionService, CameraSelector.DEFAULT_BACK_CAMERA, capture)
                }
                val zoom = configureZoom(rearCamera)
                cameraView.value = if (cameraWithPreview == null) "$zoom · Live preview unavailable" else zoom
                capture
            }.getOrNull()
            if (camera == null) cameraView.value = "Rear camera unavailable"
            launch { captureLoop(feed, camera, config) }
            launch(Dispatchers.IO) { uploadLoop(config) }
            launch(Dispatchers.IO) { heartbeatLoop(config, mock, camera != null) }
            if (!mock) launch(Dispatchers.IO) {
                if (settings.getBoolean("ble", false)) {
                    val adapter = getSystemService(BluetoothManager::class.java)?.adapter
                    if (adapter != null) bleLoop(this@InspectionService, adapter, config.mac, onLine = { line ->
                        handleControllerLine(line, feed)
                    }, onDisconnect = {
                        controllerPulse = null
                        latestReadings = null
                    })
                } else bluetoothLoop(config.mac, feed)
            }
        }
        return START_NOT_STICKY
    }

    private data class Config(val server: String, val key: String, val device: String,
                              val segment: String, val km: String, val mac: String)
    private fun setting(name: String) = settings.getString(name, "").orEmpty()

    private suspend fun awaitCamera() = suspendCancellableCoroutine { continuation ->
        val future = cameraProvider
        future.addListener({
            if (continuation.isActive) continuation.resume(runCatching { future.get() }.getOrNull())
        }, ContextCompat.getMainExecutor(this))
    }

    private suspend fun configureZoom(camera: Camera): String {
        val zoom = camera.cameraInfo.zoomState.value
        if (zoom == null || zoom.minZoomRatio > 0.6f || zoom.maxZoomRatio < 0.6f) {
            return "Default rear camera · 0.6× unavailable"
        }
        val future = camera.cameraControl.setZoomRatio(0.6f)
        val applied = withTimeoutOrNull(2500) {
            suspendCancellableCoroutine<Boolean> { continuation ->
                future.addListener({
                    continuation.resume(runCatching { future.get() }.isSuccess)
                }, ContextCompat.getMainExecutor(this@InspectionService))
            }
        } == true
        return if (applied) "Rear camera · 0.6×" else "Rear camera · 0.6× could not be applied"
    }

    private fun handleControllerLine(line: String, feed: Channel<Frame>) {
        Protocol.readings(line)?.let { latestReadings = SystemClock.elapsedRealtime() to it }
        val frame = Protocol.parse(line) ?: return
        if (frame.type == "HB") controllerPulse = SystemClock.elapsedRealtime()
        else {
            val now = SystemClock.elapsedRealtime()
            val readings = latestReadings?.takeIf { now - it.first <= 2000 }?.second
            feed.trySend(frame.copy(sensorReadings = readings))
        }
    }

    private suspend fun captureLoop(feed: Channel<Frame>, camera: ImageCapture?, config: Config) {
        val last = mutableMapOf<String, Long>()
        val session = UUID.randomUUID().toString()
        var ordinal = 0L
        for (frame in feed) {
            val tick = SystemClock.elapsedRealtime()
            if (frame.type != "IR_GAP" && frame.type != "IR_OBSTRUCTION") {
                if (last[frame.type]?.let { tick-it < 5000 } == true) continue
                last[frame.type] = tick
            }
            val description = when (frame.type) {
                "IR_GAP" -> "Critical event · Track gap"
                "IR_OBSTRUCTION" -> "Critical event · Object detected"
                else -> "Object detected"
            }
            val readings = when {
                frame.sequence == null -> "Mock event · No hardware readings"
                frame.sensorReadings != null -> "Last readings before alert\n${frame.sensorReadings}"
                else -> "No recent sensor readings received"
            }
            eventDisplay.value = "$description\n$readings"
            captureStatus.value = if (camera == null) "Camera unavailable" else "Preparing photo…"
            val id = "$session-${frame.sequence ?: "mock"}-${++ordinal}"
            val before = withContext(Dispatchers.IO) {
                ring.pick(System.currentTimeMillis() - LEAD_MS)?.let { jpeg ->
                    runCatching { File(filesDir, "$id-pre.jpg").also { it.writeBytes(jpeg) }.absolutePath }.getOrNull()
                }
            }
            val event = Event(id, config.device, frame.type, config.segment, config.km, System.currentTimeMillis(),
                frame.sequence, photoPre = before)
            events.insert(event)
            val file = File(filesDir, "$id.jpg")
            val (photo, location) = coroutineScope {
                val capture = async {
                    if (camera == null) return@async null
                    captureStatus.value = "Taking a photo now…"
                    val photo = withTimeoutOrNull(9000) { capture(camera, file) }
                    captureStatus.value = if (photo != null) "Photo captured" else "Photo capture failed"
                    photo
                }
                val gps = async { locate() }
                capture.await() to gps.await()
            }
            events.update(event.copy(photo = photo, lat = location?.latitude, lon = location?.longitude,
                accuracy = location?.accuracy, ready = true))
        }
    }

    private suspend fun locate(): Location? {
        val token = CancellationTokenSource()
        return try {
            withTimeoutOrNull(4500) {
                LocationServices.getFusedLocationProviderClient(this@InspectionService)
                    .getCurrentLocation(Priority.PRIORITY_HIGH_ACCURACY, token.token).await()
            }
        } catch (_: SecurityException) { null }
          catch (_: com.google.android.gms.common.api.ApiException) { null }
          finally { token.cancel() }
    }

    private suspend fun capture(camera: ImageCapture, file: File): String? =
        suspendCancellableCoroutine { continuation ->
            camera.takePicture(ImageCapture.OutputFileOptions.Builder(file).build(),
                ContextCompat.getMainExecutor(this), object : ImageCapture.OnImageSavedCallback {
                    override fun onImageSaved(result: ImageCapture.OutputFileResults) {
                        if (continuation.isActive && file.length() <= 5L*1024*1024)
                            continuation.resume(file.absolutePath)
                        else {
                            file.delete()
                            if (continuation.isActive) continuation.resume(null)
                        }
                    }
                    override fun onError(error: ImageCaptureException) {
                        file.delete()
                        if (continuation.isActive) continuation.resume(null)
                    }
                })
        }

    private suspend fun bluetoothLoop(mac: String, feed: Channel<Frame>) {
        val serial = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
        while (currentCoroutineContext().isActive) {
            try {
                val adapter = getSystemService(BluetoothManager::class.java)?.adapter
                    ?: throw IOException("Bluetooth unavailable")
                val connection = adapter.getRemoteDevice(mac).createRfcommSocketToServiceRecord(serial)
                socket = connection
                connection.use {
                    it.connect()
                    val buffer = StringBuilder()
                    var overflow = false
                    while (currentCoroutineContext().isActive) {
                        val byte = it.inputStream.read()
                        if (byte < 0) break
                        if (byte == 10) {
                            if (!overflow) handleControllerLine(buffer.toString(), feed)
                            buffer.clear()
                            overflow = false
                        } else if (buffer.length < 160) buffer.append(byte.toChar())
                        else overflow = true
                    }
                }
            } catch (_: IOException) {
                // Pairing, link drops and disabled Bluetooth all retry.
            } catch (_: SecurityException) {
                status.value = "Bluetooth permission lost"
            } finally {
                socket = null
                controllerPulse = null
                latestReadings = null
            }
            delay(3000)
        }
    }

    private fun post(config: Config, path: String, body: RequestBody): Int {
        val request = Request.Builder().url(config.server + path).header("X-API-Key", config.key)
            .post(body).build()
        return http.newCall(request).execute().use { it.code }
    }

    private suspend fun uploadLoop(config: Config) {
        while (currentCoroutineContext().isActive) {
            val event = events.due(System.currentTimeMillis())
            if (event == null) { delay(1000); continue }
            val files = listOfNotNull(event.photoPre, event.photo).map(::File).filter(File::isFile)
            val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            mapOf("device_id" to event.device, "client_event_id" to event.id, "segment" to event.segment,
                "km" to event.km, "sensor" to event.sensor).forEach { (name, value) -> body.addFormDataPart(name, value) }
            event.sequence?.let { body.addFormDataPart("sequence", it.toString()) }
            event.lat?.let { body.addFormDataPart("lat", it.toString()) }
            event.lon?.let { body.addFormDataPart("lon", it.toString()) }
            event.accuracy?.let { body.addFormDataPart("accuracy", it.toString()) }
            files.forEach { body.addFormDataPart("image", it.name, it.asRequestBody("image/jpeg".toMediaType())) }
            val result = runCatching { post(config, "/reports", body.build()) }.getOrNull()
            if (result != null && result in 200..299) {
                events.delete(event)
                files.forEach(File::delete)
            } else {
                val attempts = event.attempts + 1
                val backoff = minOf(300_000L, 2_000L shl minOf(attempts-1, 8))
                events.update(event.copy(attempts = attempts, next = System.currentTimeMillis()+backoff,
                    failure = result?.let { "HTTP $it" } ?: "Server unreachable"))
            }
        }
    }

    private suspend fun heartbeatLoop(config: Config, mock: Boolean, camera: Boolean) {
        while (currentCoroutineContext().isActive) {
            val queue = events.all()
            val age = queue.firstOrNull()?.let { ((System.currentTimeMillis()-it.created)/1000).coerceAtLeast(0) } ?: 0
            val controller = mock || controllerPulse?.let { SystemClock.elapsedRealtime()-it < 60000 } == true
            val payload = JSONObject().put("device_id", config.device).put("queue_count", queue.size)
                .put("queue_age", age).put("controller", controller).put("camera", camera)
            val code = runCatching { post(config, "/heartbeat", payload.toString().toRequestBody("application/json".toMediaType())) }.getOrNull()
            status.value = "${if (mock) "Mock" else if (controller) "Controller online" else "Waiting for controller heartbeat"} · " +
                "${if (code != null && code in 200..299) "Server online" else "Server unavailable"} · ${if (camera) "Camera ready" else "Camera unavailable"}"
            delay(15000)
        }
    }

    private fun BluetoothSocket.closeQuietly() { runCatching { close() } }

    override fun onDestroy() {
        mockInput = null
        intake?.close()
        socket?.closeQuietly()
        running?.cancel()
        analysisExecutor.shutdown()
        status.value = "Inspection stopped"
        previewFrame.value = null
        cameraView.value = "Camera preview starts with inspection"
        captureStatus.value = ""
        eventDisplay.value = null
        super.onDestroy()
    }
}
