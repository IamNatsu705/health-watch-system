import { App } from '@capacitor/app'
import { Capacitor } from '@capacitor/core'
import { LocalNotifications } from '@capacitor/local-notifications'

const CHANNEL_ID = 'health-watch-fall-alerts'
const ENABLED_KEY = 'health-watch-native-alerts-enabled'
const LAST_KEY = 'health-watch-last-fall-notification'

export const nativePlatform = Capacitor.isNativePlatform()

export function notificationsEnabled() {
  return nativePlatform && localStorage.getItem(ENABLED_KEY) === '1'
}

export async function notificationPermission() {
  if (!nativePlatform) return 'unsupported'
  const result = await LocalNotifications.checkPermissions()
  return result.display
}

export async function enableNativeNotifications() {
  if (!nativePlatform) return 'unsupported'
  let permission = await notificationPermission()
  if (permission !== 'granted') {
    permission = (await LocalNotifications.requestPermissions()).display
  }
  if (permission === 'granted') {
    await LocalNotifications.createChannel({
      id: CHANNEL_ID,
      name: 'Cảnh báo ngã và SOS',
      description: 'Cảnh báo ưu tiên cao từ thiết bị Health Watch',
      importance: 5,
      visibility: 1,
      vibration: true,
      lights: true,
      lightColor: '#D92D43',
    })
    localStorage.setItem(ENABLED_KEY, '1')
  }
  return permission
}

export function disableNativeNotifications() {
  localStorage.setItem(ENABLED_KEY, '0')
}

function notificationId(key) {
  let value = 0
  for (let index = 0; index < key.length; index += 1) {
    value = ((value << 5) - value + key.charCodeAt(index)) | 0
  }
  return ((value >>> 0) % 2147483647) || 1
}

export async function notifyActiveFall({ deviceId, state, event }) {
  if (!notificationsEnabled() || !state?.red_led_active || state?.source !== 'fall') return false
  const key = `${deviceId}:${state.reported_at || state.expires_at || 'active'}:${Boolean(state.buzzer_active)}`
  if (localStorage.getItem(LAST_KEY) === key) return false

  const alarm = event?.event_type === 'fall_alarm' || state.buzzer_active
  await LocalNotifications.schedule({
    notifications: [{
      id: notificationId(key),
      channelId: CHANNEL_ID,
      title: alarm ? 'CẢNH BÁO NGÃ KHẨN CẤP' : 'Phát hiện nguy cơ ngã',
      body: alarm
        ? `${deviceId}: người đeo chưa phản hồi. Hãy kiểm tra ngay.`
        : `${deviceId}: thiết bị đang chờ người đeo xác nhận an toàn.`,
      extra: { deviceId, eventType: event?.event_type || 'fall_active' },
      autoCancel: true,
    }],
  })
  localStorage.setItem(LAST_KEY, key)
  return true
}

export async function onAppResume(callback) {
  if (!nativePlatform) return null
  return App.addListener('appStateChange', ({ isActive }) => {
    if (isActive) callback()
  })
}
