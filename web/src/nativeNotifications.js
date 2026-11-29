import { App } from '@capacitor/app'
import { Capacitor } from '@capacitor/core'
import { LocalNotifications } from '@capacitor/local-notifications'

const CHANNEL_ID = 'health-watch-safety-alerts-v2'
const ENABLED_KEY = 'health-watch-native-alerts-enabled'
const LAST_KEY = 'health-watch-last-safety-notification-v2'
let channelReady

async function ensureAlertChannel() {
  if (!channelReady) {
    channelReady = LocalNotifications.createChannel({
      id: CHANNEL_ID,
      name: 'Cảnh báo khẩn cấp Health Watch',
      description: 'Cảnh báo ngã và SOS từ thiết bị',
      sound: 'health_watch_alarm.wav',
      importance: 5,
      visibility: 1,
      vibration: true,
      lights: true,
      lightColor: '#D92D43',
    }).catch(exc => { channelReady = null; throw exc })
  }
  return channelReady
}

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
    await ensureAlertChannel()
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

export async function notifyActiveSafetyAlert({ deviceId, state, event }) {
  if (!notificationsEnabled()) return false
  const active = state?.red_led_active && ['fall', 'sos'].includes(state.source)
  const eventAt = Date.parse(event?.occurred_at || '')
  const recentSos = !active && event?.event_type === 'sos_pressed'
    && Number.isFinite(eventAt) && Date.now() - eventAt <= 60000 && eventAt - Date.now() <= 5000
  if (!active && !recentSos) return false
  const key = active
    ? `${deviceId}:${state.source}:${state.reported_at || state.expires_at || 'active'}:${Boolean(state.buzzer_active)}`
    : `${deviceId}:sos-event:${event.event_id}`
  if (localStorage.getItem(LAST_KEY) === key) return false

  await ensureAlertChannel()
  const sos = recentSos || state.source === 'sos'
  const alarm = sos || event?.event_type === 'fall_alarm' || state.buzzer_active
  const title = sos ? 'SOS · NGƯỜI ĐEO CẦN TRỢ GIÚP' : (alarm ? 'BÁO ĐỘNG NGÃ · KIỂM TRA NGAY' : 'CẢNH BÁO · NGUY CƠ NGÃ')
  const body = recentSos
    ? `${deviceId}: nút SOS vừa được nhấn. Hãy xác nhận người đeo an toàn.`
    : sos ? `${deviceId}: nút SOS trên thiết bị đang được nhấn. Hãy kiểm tra ngay.`
    : (alarm ? `${deviceId}: người đeo chưa phản hồi. Hãy kiểm tra ngay.` : `${deviceId}: thiết bị đang chờ người đeo xác nhận an toàn.`)
  await LocalNotifications.schedule({
    notifications: [{
      id: notificationId(key),
      channelId: CHANNEL_ID,
      title,
      body,
      largeBody: body,
      summaryText: 'Health Watch · Cảnh báo khẩn cấp',
      extra: { deviceId, eventType: event?.event_type || `${state.source}_active` },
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
