package com.touchlink.app

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.SocketTimeoutException
import java.net.URL
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {

    private lateinit var etIp: EditText
    private lateinit var tvStatus: TextView
    private lateinit var btnConnect: Button
    private lateinit var btnDiscover: Button

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        etIp = findViewById(R.id.etIp)
        tvStatus = findViewById(R.id.tvStatus)
        btnConnect = findViewById(R.id.btnConnect)
        btnDiscover = findViewById(R.id.btnDiscover)

        // Smooth staggered entrance animations
        val tvBadge = findViewById<android.view.View>(R.id.tvBadge)
        val headerBox = findViewById<android.view.View>(R.id.headerBox)
        val cardBox = findViewById<android.view.View>(R.id.cardBox)
        tvBadge.alpha = 0f
        tvBadge.translationY = -16f
        tvBadge.animate().alpha(1f).translationY(0f).setDuration(360).start()

        headerBox.alpha = 0f
        headerBox.translationY = -20f
        headerBox.animate().alpha(1f).translationY(0f).setStartDelay(80).setDuration(400).start()

        cardBox.alpha = 0f
        cardBox.scaleX = 0.94f
        cardBox.scaleY = 0.94f
        cardBox.animate().alpha(1f).scaleX(1f).scaleY(1f).setStartDelay(160).setDuration(420)
            .setInterpolator(android.view.animation.DecelerateInterpolator()).start()

        val prefs = getSharedPreferences("touchlink", Context.MODE_PRIVATE)
        val savedIp = prefs.getString("last_ip", "192.168.137.1") ?: "192.168.137.1"
        etIp.setText(savedIp)

        // Ask microphone permission upfront so tablet mic streaming works smoothly
        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            ActivityCompat.requestPermissions(this, arrayOf(Manifest.permission.RECORD_AUDIO), 101)
        }

        btnConnect.setOnClickListener { view ->
            view.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            val ip = etIp.text.toString().trim()
            if (ip.isEmpty()) {
                tvStatus.text = "Please enter your laptop IP address."
                return@setOnClickListener
            }
            prefs.edit().putString("last_ip", ip).apply()
            val intent = Intent(this, StreamActivity::class.java)
            intent.putExtra("host", ip)
            startActivity(intent)
        }

        btnDiscover.setOnClickListener { view ->
            view.performHapticFeedback(android.view.HapticFeedbackConstants.VIRTUAL_KEY)
            discoverLaptop()
        }

        // Automatically check for a newer APK from the laptop server on launch
        checkForUpdate(savedIp)
    }

    private fun currentVersionCode(): Long {
        val info = packageManager.getPackageInfo(packageName, 0)
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) info.longVersionCode else @Suppress("DEPRECATION") info.versionCode.toLong()
    }

    private fun checkForUpdate(host: String) {
        if (host.isBlank()) return
        thread(name = "MirrorTouch-UpdateCheck") {
            try {
                val conn = URL("http://$host:9994/version").openConnection() as HttpURLConnection
                conn.connectTimeout = 2000
                conn.readTimeout = 2000
                if (conn.responseCode != 200) {
                    conn.disconnect()
                    return@thread
                }
                val body = conn.inputStream.bufferedReader().readText()
                conn.disconnect()
                val json = JSONObject(body)
                val serverCode = json.optLong("versionCode", 0L)
                val serverName = json.optString("versionName", serverCode.toString())
                val sizeBytes = json.optLong("size", 0L)
                val localCode = currentVersionCode()

                if (serverCode > localCode) {
                    val mb = String.format("%.1f", sizeBytes / (1024.0 * 1024.0))
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                            .setTitle("New Update Available (v$serverName)")
                            .setMessage("A newer MirrorTouch version is ready on your laptop ($mb MB).\n\nDownload and install now?")
                            .setPositiveButton("Download & Install") { _, _ ->
                                downloadAndInstallUpdate(host, serverName)
                            }
                            .setNegativeButton("Later", null)
                            .show()
                    }
                }
            } catch (_: Exception) {
                // Server might not be running yet — stay silent
            }
        }
    }

    private fun downloadAndInstallUpdate(host: String, versionName: String) {
        tvStatus.text = "Downloading update v$versionName..."
        thread(name = "MirrorTouch-UpdateDownload") {
            try {
                val conn = URL("http://$host:9994/MirrorTouch.apk").openConnection() as HttpURLConnection
                conn.connectTimeout = 5000
                conn.readTimeout = 30000
                if (conn.responseCode != 200) {
                    conn.disconnect()
                    runOnUiThread { tvStatus.text = "Update download failed (HTTP ${conn.responseCode})." }
                    return@thread
                }
                val total = conn.contentLengthLong.coerceAtLeast(1L)
                val outFile = File(cacheDir, "MirrorTouch-update.apk")
                if (outFile.exists()) outFile.delete()
                conn.inputStream.use { input ->
                    FileOutputStream(outFile).use { output ->
                        val buf = ByteArray(16384)
                        var copied = 0L
                        var lastPct = -1
                        while (true) {
                            val n = input.read(buf)
                            if (n <= 0) break
                            output.write(buf, 0, n)
                            copied += n
                            val pct = ((copied * 100) / total).toInt().coerceIn(0, 100)
                            if (pct != lastPct && (pct % 10 == 0 || pct == 100)) {
                                lastPct = pct
                                runOnUiThread { tvStatus.text = "Downloading v$versionName... $pct%" }
                            }
                        }
                    }
                }
                conn.disconnect()

                runOnUiThread {
                    tvStatus.text = "Opening installer for v$versionName..."
                    val uri = FileProvider.getUriForFile(this, "$packageName.fileprovider", outFile)
                    val intent = Intent(Intent.ACTION_VIEW).apply {
                        setDataAndType(uri, "application/vnd.android.package-archive")
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                    }
                    startActivity(intent)
                }
            } catch (e: Exception) {
                runOnUiThread { tvStatus.text = "Update error: ${e.message}" }
            }
        }
    }

    private fun discoverLaptop() {
        tvStatus.text = "Searching local Wi-Fi / Hotspot..."
        btnDiscover.isEnabled = false
        thread {
            var foundIp: String? = null
            var foundName: String? = null
            var socket: DatagramSocket? = null
            try {
                socket = DatagramSocket()
                socket.broadcast = true
                socket.soTimeout = 2000

                val msg = "TOUCHLINK_PING".toByteArray(Charsets.UTF_8)
                val targets = listOf("255.255.255.255", "192.168.137.1", "192.168.43.1")
                for (t in targets) {
                    try {
                        val pkt = DatagramPacket(msg, msg.size, InetAddress.getByName(t), 9997)
                        socket.send(pkt)
                    } catch (_: Exception) {}
                }

                val buf = ByteArray(1024)
                val resp = DatagramPacket(buf, buf.size)
                socket.receive(resp)
                val text = String(resp.data, 0, resp.length, Charsets.UTF_8)
                if (text.startsWith("TOUCHLINK_PONG|")) {
                    val parts = text.split("|")
                    foundIp = resp.address.hostAddress
                    foundName = if (parts.size > 1) parts[1] else "Laptop"
                }
            } catch (_: SocketTimeoutException) {
            } catch (e: Exception) {
                runOnUiThread {
                    tvStatus.text = "Search error: ${e.message}"
                }
            } finally {
                socket?.close()
            }

            runOnUiThread {
                btnDiscover.isEnabled = true
                if (foundIp != null) {
                    etIp.setText(foundIp)
                    tvStatus.text = "Found: $foundName ($foundIp)"
                    checkForUpdate(foundIp!!)
                } else {
                    tvStatus.text = "Not found. Make sure server is running and type IP manually."
                }
            }
        }
    }
}
