package com.jarvisos.phoneactions

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.AlarmClock
import android.provider.ContactsContract.CommonDataKinds.Phone
import android.provider.MediaStore
import android.provider.Settings
import com.facebook.react.bridge.ReactContext
import com.facebook.react.common.LifecycleState
import expo.modules.kotlin.functions.Queues
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.text.Normalizer
import java.util.Locale

class PhoneActionsModule : Module() {
  override fun definition() = ModuleDefinition {
    Name("JarvisPhoneActions")

    AsyncFunction("lookupContactNumbers") { filters: List<String> ->
      val context = checkNotNull(appContext.reactContext)
      check(context.checkSelfPermission(Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED)
      require(filters.size in 1..8 && filters.all { it.matches(NAME_FILTER) })
      val needles = filters.map(::foldName).distinct()
      val columns = arrayOf(Phone.CONTACT_ID, Phone.DISPLAY_NAME, Phone.NUMBER, Phone.TYPE, Phone.LABEL)
      // Query local phone rows directly. Android's FILTER_URI may drop inflected Cyrillic
      // names or use a vendor-specific index; the private address book stays on-device.
      val result = linkedMapOf<String, Pair<Int, Map<String, String>>>()
      val cursor = checkNotNull(context.contentResolver.query(Phone.CONTENT_URI, columns, null, null, null))
      cursor.use {
        var examined = 0
        while (examined++ < 20000 && it.moveToNext()) {
          val id = it.getLong(0).toString()
          val name = it.getString(1)?.trim().orEmpty()
          val raw = it.getString(2).orEmpty().trim()
          if (!raw.matches(FORMATTED_PHONE) || name.isEmpty()) continue
          val phone = raw.replace(PHONE_SEPARATORS, "")
          if (!phone.matches(PHONE_NUMBER)) continue
          val tokens = NAME_TOKEN.findAll(foldName(name)).map { x -> x.value }.toList()
          var score = 0
          for (needle in needles) {
            score += when { tokens.any { token -> token == needle } -> 3
              tokens.any { token -> token.startsWith(needle) } -> 1
              else -> 0 }
          }
          if (score == 0) continue
          val label = runCatching { Phone.getTypeLabel(context.resources, it.getInt(3), it.getString(4)).toString() }.getOrDefault("")
          result.putIfAbsent("$id:$phone", score to mapOf("contactId" to id, "name" to name, "phone" to phone, "label" to label))
        }
      }
      result.values.sortedByDescending { it.first }.take(240).map { it.second }
    }

    AsyncFunction("openSquare") { ->
      val intent = appContext.currentActivity?.packageManager?.getLaunchIntentForPackage(SQUARE_PACKAGE)
      intent != null && launch(intent)
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("openCamera") { ->
      launch(Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA))
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("openWifi") { ->
      val panelOpened = Build.VERSION.SDK_INT >= 29 && launch(Intent(Settings.Panel.ACTION_WIFI))
      panelOpened || launch(Intent(Settings.ACTION_WIFI_SETTINGS))
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("openDialer") { number: String ->
      require(number.matches(PHONE_NUMBER))
      launch(Intent(Intent.ACTION_DIAL, Uri.fromParts("tel", number, null)))
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("openSmsDraft") { number: String, message: String ->
      require(number.matches(PHONE_NUMBER) && message.isNotBlank() && message.length <= 500)
      launch(Intent(Intent.ACTION_SENDTO, Uri.fromParts("smsto", number, null)).putExtra("sms_body", message))
    }.runOnQueue(Queues.MAIN)

    AsyncFunction("openAlarm") { hour: Int, minute: Int ->
      require(hour in 0..23 && minute in 0..59)
      launch(Intent(AlarmClock.ACTION_SET_ALARM)
        .putExtra(AlarmClock.EXTRA_HOUR, hour)
        .putExtra(AlarmClock.EXTRA_MINUTES, minute)
        .putExtra(AlarmClock.EXTRA_SKIP_UI, false))
    }.runOnQueue(Queues.MAIN)
  }

  private fun launch(intent: Intent): Boolean {
    val activity = appContext.currentActivity ?: return false
    if (activity.isFinishing || activity.isDestroyed) return false
    // A React Native Modal owns window focus, but the host Activity remains resumed.
    if ((appContext.reactContext as? ReactContext)?.lifecycleState != LifecycleState.RESUMED) return false
    return try {
      activity.startActivity(intent)
      true
    } catch (_: ActivityNotFoundException) {
      false
    } catch (_: SecurityException) {
      false
    }
  }

  private fun foldName(text: String): String =
    Normalizer.normalize(text, Normalizer.Form.NFKC).lowercase(Locale.ROOT).replace('ё', 'е')

  private companion object {
    const val SQUARE_PACKAGE = "dev.lelonio.square"
    val NAME_TOKEN = Regex("""\p{L}+""")
    val NAME_FILTER = Regex("""\p{L}{2,75}""")
    val FORMATTED_PHONE = Regex("""\+?[0-9() .\s-]{7,30}""")
    val PHONE_SEPARATORS = Regex("""[() .\s-]""")
    val PHONE_NUMBER = Regex("""\+?[0-9]{7,15}""")
  }
}
