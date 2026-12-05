package dev.humanattention.human_attention

import android.app.Activity
import android.content.Intent
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel
import java.io.File

class MainActivity : FlutterActivity() {
    private var pending: MethodChannel.Result? = null
    private var source: String? = null

    override fun configureFlutterEngine(engine: FlutterEngine) {
        super.configureFlutterEngine(engine)
        MethodChannel(engine.dartExecutor.binaryMessenger, "human_attention/downloads").setMethodCallHandler { call, result ->
            if (call.method != "save") { result.notImplemented(); return@setMethodCallHandler }
            if (pending != null) { result.error("busy", "A save dialog is already open", null); return@setMethodCallHandler }
            source = call.argument<String>("path")
            pending = result
            val intent = Intent(Intent.ACTION_CREATE_DOCUMENT).apply {
                addCategory(Intent.CATEGORY_OPENABLE)
                type = call.argument<String>("mime") ?: "application/octet-stream"
                putExtra(Intent.EXTRA_TITLE, call.argument<String>("name"))
            }
            startActivityForResult(intent, 501)
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != 501) return
        val result = pending ?: return
        val path = source
        pending = null
        source = null
        if (resultCode != Activity.RESULT_OK || data?.data == null || path == null) { result.success(false); return }
        val uri = data.data!!
        Thread {
            try {
                contentResolver.openOutputStream(uri, "wt")!!.use { output -> File(path).inputStream().use { it.copyTo(output) } }
                runOnUiThread { result.success(true) }
            } catch (e: Exception) {
                runOnUiThread { result.error("save", "Could not save image", null) }
            }
        }.start()
    }
}
