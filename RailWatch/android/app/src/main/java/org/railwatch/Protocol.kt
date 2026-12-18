package org.railwatch

data class Frame(val type: String, val sequence: Long?, val sensorReadings: String? = null)

object Protocol {
    val sensors = setOf("IR_GAP", "IR_OBSTRUCTION", "UV_OBJECT")

    private val telemetry = Regex(
        """(?:(?:AUTO|MANUAL) \| )?LED:(GREEN|RED) \| US:(none|[0-9.]+cm) \| IR_L:(detected|none) \| IR_R:(detected|none)(?: \| (?:ON_MS:[0-9]+|MOTORS:(?:BACKWARD|STOP)))?"""
    )

    fun readings(line: String): String? {
        val match = telemetry.matchEntire(line.trimEnd('\r')) ?: return null
        val (led, distance, left, right) = match.destructured
        return "Ultrasonic: ${if (distance == "none") "No echo" else distance}\n" +
            "Left IR: ${if (left == "detected") "Track detected" else "Track missing"} · " +
            "Right IR: ${if (right == "detected") "Track detected" else "Track missing"}\n" +
            "Controller LED: $led"
    }

    fun parse(line: String): Frame? {
        val fields = line.trimEnd('\r').split(',')
        if (fields.size != 3) return null
        val (type, text, checksum) = fields
        if (type !in sensors && type != "HB") return null
        val sequence = text.toLongOrNull()?.takeIf { it in 0..4294967295 } ?: return null
        if (checksum.length != 2 || checksum.toIntOrNull(16) != crc("$type,$text")) return null
        return Frame(type, sequence)
    }

    fun crc(text: String): Int {
        var crc = 0
        for (byte in text.toByteArray(Charsets.US_ASCII)) {
            crc = crc xor (byte.toInt() and 255)
            repeat(8) {
                crc = ((crc shl 1) xor (if (crc and 128 != 0) 7 else 0)) and 255
            }
        }
        return crc
    }
}
