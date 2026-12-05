package com.jarvisos.phoneactions

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.provider.ContactsContract.CommonDataKinds.Phone
import android.provider.MediaStore
import android.provider.Settings
import com.facebook.react.bridge.ReactContext
import com.facebook.react.common.LifecycleState
import expo.modules.kotlin.functions.Queues
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

class PhoneActionsModule : Module() {
  override fun definition() = ModuleDefinition {
    Name("JarvisPhoneActions")

    AsyncFunction("lookupContactNumbers") { filters: List<String> ->
      val context = checkNotNull(appContext.reactContext)
      check(context.checkSelfPermission(Manifest.permission.READ_CONTACTS) == PackageManager.PERMISSION_GRANTED)
      require(filters.size in 1..2 && filters.all { it.matches(NAME_FILTER) })
      val columns = arrayOf(Phone.CONTACT_ID, Phone.DISPLAY_NAME, Phone.NUMBER, Phone.TYPE, Phone.LABEL)
      val result = linkedMapOf<String, Map<String, String>>()
      for (filter in filters) {
        // Use Android's local name index, not enterprise or remote-directory contacts.
        val uri = Phone.CONTENT_FILTER_URI.buildUpon().appendPath(filter)
          .appendQueryParameter(ContactsContract.DIRECTORY_PARAM_KEY, ContactsContract.Directory.DEFAULT.toString())
          .appendQueryParameter(Phone.SEARCH_PHONE_NUMBER_KEY, "false")
          .appendQueryParameter(Phone.SEARCH_DISPLAY_NAME_KEY, "true")
          .build()
        val cursor = checkNotNull(context.contentResolver.query(uri, columns, null, null, null))
        cursor.use {
          var examined = 0
          while (examined++ < 120 && it.moveToNext()) {
            val id = it.getLong(0).toString()
            val name = it.getString(1)?.trim().orEmpty()
            val raw = it.getString(2).orEmpty().trim()
            if (!raw.matches(FORMATTED_PHONE) || name.isEmpty()) continue
            val phone = raw.replace(PHONE_SEPARATORS, "")
            if (!phone.matches(PHONE_NUMBER)) continue
            val label = Phone.getTypeLabel(context.resources, it.getInt(3), it.getString(4)).toString()
            result.putIfAbsent("$id:$phone", mapOf("contactId" to id, "name" to name, "phone" to phone, "label" to label))
          }
        }
      }
      result.values.toList()
    }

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

  private companion object {
    val NAME_FILTER = Regex("""\p{L}{2,75}""")
    val FORMATTED_PHONE = Regex("""\+?[0-9() .\s-]{7,30}""")
    val PHONE_SEPARATORS = Regex("""[() .\s-]""")
    val PHONE_NUMBER = Regex("""\+?[0-9]{7,15}""")
  }
}
