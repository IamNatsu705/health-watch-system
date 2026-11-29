<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, getApiBase, isNativeApp, setApiBase } from './api'
import AppIcon from './AppIcon.vue'
import StepComparison from './StepComparison.vue'
import {
  disableNativeNotifications,
  enableNativeNotifications,
  notificationPermission,
  notificationsEnabled,
  notifyActiveSafetyAlert,
  onAppResume,
} from './nativeNotifications'

const DEVICE_KEY = 'health-watch-device'
const VIEW_KEY = 'health-watch-view'
const WEEK_REFRESH_MS = 60000
const DAY_REFRESH_MS = 15000
const REFRESH_MS = 15000
const ALERT_REFRESH_MS = 2000
const navigation = [
  { id: 'overview', label: 'Tổng quan', icon: 'overview' },
  { id: 'activity', label: 'Hoạt động', icon: 'activity' },
  { id: 'alerts', label: 'Cảnh báo', icon: 'alert' },
  { id: 'profile', label: 'Hồ sơ', icon: 'user' },
]

const storedView = localStorage.getItem(VIEW_KEY)
const activeView = ref(navigation.some(item => item.id === storedView) ? storedView : 'overview')
const devices = ref([])
const selectedId = ref('')
const latest = ref(null)
const history = ref([])
const events = ref([])
const daily = ref([])
const dailyError = ref('')
const profile = ref(null)
const profileFor = ref('')
const profileForm = ref({ height_cm: '', weight_kg: '', step_length_m: '' })
const profileSaving = ref(false)
const profileMessage = ref('')
const profileError = ref(false)
const error = ref('')
const loading = ref(true)
const updatedAt = ref(null)
const now = ref(Date.now())
const apiAddress = ref(getApiBase())
const apiSaved = ref(false)
const commandSending = ref(false)
const commandMessage = ref('')
const commandError = ref(false)
const notificationStatus = ref('unsupported')
const notificationBusy = ref(false)
const notificationMessage = ref('')
const remoteAlert = ref({ known: false, buzzer_active: false, red_led_active: false, source: 'unknown', pending: false, pending_active: null })

let refreshTimer
let alertTimer
let clockTimer
let appStateHandle
let refreshToken = 0
let refreshRunning = false
let refreshQueued = false
let alertRunning = false
let alertQueued = false
let dataGeneration = 0
let weekFetchedAt = 0
let dayFetchedAt = 0
let pendingAlert = null

const eventLabels = {
  fall_detected: 'Phát hiện nguy cơ ngã, đang chờ xác nhận',
  fall_cancelled: 'Người đeo xác nhận an toàn',
  fall_alarm: 'Báo động ngã do không nhận được phản hồi',
  fall_acknowledged: 'Đã xác nhận và tắt báo động ngã',
  sos_pressed: 'Người đeo đã nhấn nút SOS',
  sos_released: 'Người đeo đã thả nút SOS',
}
const imuLabels = {
  starting: 'Đang khởi động cảm biến chuyển động',
  error: 'Không đọc được cảm biến chuyển động',
  frozen: 'Cảm biến chuyển động không phản hồi',
  saturated: 'Ghi nhận va chạm vượt thang đo',
}

function sessionId() {
  let id = sessionStorage.getItem('health-watch-session')
  if (!id) {
    id = crypto.randomUUID()
    sessionStorage.setItem('health-watch-session', id)
  }
  return id
}

function logActivity(action, deviceId = null) {
  if (import.meta.env.VITE_ACTIVITY_LOGGING_ENABLED !== 'true') return
  api.activity({ session_id: sessionId(), action, device_id: deviceId }).catch(() => {})
}

function setView(view) {
  activeView.value = view
  localStorage.setItem(VIEW_KEY, view)
  window.scrollTo({ top: 0, behavior: 'smooth' })
}

function timeLabel(value, includeDate = true) {
  if (!value) return '—'
  const date = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('vi-VN', includeDate
    ? { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' }
    : { hour: '2-digit', minute: '2-digit', second: '2-digit' })
}

function ageLabel(seconds) {
  if (seconds === null || seconds === undefined) return 'chưa rõ'
  if (seconds < 60) return `${Math.round(seconds)} giây trước`
  if (seconds < 3600) return `${Math.round(seconds / 60)} phút trước`
  if (seconds < 86400) return `${Math.round(seconds / 3600)} giờ trước`
  return `${Math.round(seconds / 86400)} ngày trước`
}

function dayLabel(value) {
  const date = new Date(`${value}T00:00:00`)
  const weekday = date.toLocaleDateString('vi-VN', { weekday: 'short' }).replace('Th ', 'T')
  return `${weekday} ${value.slice(8, 10)}/${value.slice(5, 7)}`
}


function friendlyError(exc, fallback) {
  const message = exc?.message || fallback
  return ({
    'Device is offline or telemetry is stale': 'Thiết bị đang offline hoặc dữ liệu đã cũ.',
    'The buzzer is already active': 'Còi cảnh báo đang bật.',
    'No retained alert state has been received from the device': 'Chưa nhận được trạng thái cảnh báo từ thiết bị.',
    'A fall or SOS alarm must be stopped on the device': 'Báo động ngã/SOS phải được tắt trực tiếp trên thiết bị.',
  })[message] || message
}

const current = computed(() => latest.value?.telemetry)
const device = computed(() => latest.value?.device)
const effectiveAge = computed(() => {
  if (current.value?.age_s === null || current.value?.age_s === undefined) return null
  const elapsed = updatedAt.value ? Math.max(0, (now.value - updatedAt.value.getTime()) / 1000) : 0
  return current.value.age_s + elapsed
})
const isFresh = computed(() => Boolean(device.value?.online && effectiveAge.value !== null && effectiveAge.value < 30))
const today = computed(() => (daily.value.length ? daily.value[daily.value.length - 1] : null))
const hasPartialDays = computed(() => daily.value.some(day => day.sessions && day.complete === false))
const weekMax = computed(() => Math.max(1, ...daily.value.map(day => day.steps || 0)))
const imuProblem = computed(() => {
  const status = current.value?.imu_status
  return status && status !== 'ok' ? imuLabels[status] || status : ''
})
const walkingLabel = computed(() => {
  if (!isFresh.value || !current.value) return 'Không có dữ liệu trực tiếp'
  if (!current.value.walking) return 'Hiện không đi bộ'
  return current.value.cadence_spm ? `Đang đi bộ · ${Math.round(current.value.cadence_spm)} bước/phút` : 'Đang đi bộ'
})
const stepSourceLabel = computed(() => {
  const source = today.value?.source || current.value?.steps_primary_source
  if (source === 'ai') return 'AI lọc chuyển động không phải đi bộ'
  if (source === 'algorithm') return 'Thuật toán đỉnh chuyển động'
  if (source === 'mixed') return 'Kết hợp AI và thuật toán'
  return 'Chưa có phiên vận động hôm nay'
})
const distanceBasisLabel = computed(() => {
  if (!profile.value) return today.value?.distance_m != null ? 'Đã tính trước khi xóa hồ sơ' : 'Cần hồ sơ chiều cao và cân nặng'
  const length = current.value?.step_length_m
  if (!length) return 'Đã lưu hồ sơ, đang chờ Pi đồng bộ'
  return `${length.toFixed(2)} m/bước · ${current.value.distance_method === 'measured' ? 'tự đo' : 'ước tính theo chiều cao'}`
})
const heartPoints = computed(() => {
  const valid = history.value.slice(-60).filter(item => item.heart_rate_bpm !== null && item.heart_rate_bpm !== undefined)
  if (valid.length < 2) return ''
  const values = valid.map(item => item.heart_rate_bpm)
  const low = Math.min(...values) - 4
  const span = Math.max(Math.max(...values) + 4 - low, 1)
  return valid.map((item, index) => `${(index / (valid.length - 1) * 100).toFixed(1)},${(48 - (item.heart_rate_bpm - low) / span * 42).toFixed(1)}`).join(' ')
})

const alertToggleOn = computed(() => remoteAlert.value.pending ? remoteAlert.value.pending_active === true : remoteAlert.value.buzzer_active)
const alertLockedReason = computed(() => (
  isFresh.value && remoteAlert.value.buzzer_active && ['fall', 'sos'].includes(remoteAlert.value.source)
    ? 'Báo động ngã hoặc SOS chỉ tắt được bằng nút trên thiết bị.' : ''
))
const canToggleAlert = computed(() => isFresh.value && remoteAlert.value.known && !alertLockedReason.value && !remoteAlert.value.pending)
const alertStateLabel = computed(() => {
  if (!isFresh.value) return 'Không xác định khi thiết bị offline'
  if (remoteAlert.value.pending) return remoteAlert.value.pending_active ? 'Đang chờ Pi bật cảnh báo' : 'Đang chờ Pi tắt cảnh báo'
  if (!remoteAlert.value.known) return 'Chưa nhận trạng thái từ Pi'
  if (!remoteAlert.value.buzzer_active) return 'Còi và đèn đang tắt'
  return ({ remote: 'Đang bật từ xa', sos: 'SOS từ người đeo', fall: 'Báo động ngã' })[remoteAlert.value.source] || 'Cảnh báo đang bật'
})
const activeSafetyAlert = computed(() => {
  const state = remoteAlert.value
  if (isFresh.value && state.known && state.red_led_active && state.source === 'sos') return {
    level: 'alarm',
    kind: 'sos',
    eyebrow: 'SOS ĐANG BẬT',
    title: 'Người đeo đang yêu cầu trợ giúp',
    text: 'Nút SOS trên Pi đang được nhấn. Hãy liên hệ hoặc tới kiểm tra người đeo ngay.',
    reportedAt: state.reported_at,
  }
  if (isFresh.value && state.known && state.red_led_active && state.source === 'fall') {
    const event = events.value.find(item => item.event_type?.startsWith('fall_'))
    const alarm = event?.event_type === 'fall_alarm' || state.buzzer_active
    return alarm
      ? { level: 'alarm', kind: 'fall', eyebrow: 'BÁO ĐỘNG NGÃ', title: 'Cần kiểm tra người đeo ngay', text: 'Thiết bị đang báo động ngã và chưa nhận được xác nhận an toàn.', reportedAt: state.reported_at }
      : { level: 'check', kind: 'fall', eyebrow: 'NGUY CƠ NGÃ', title: 'Thiết bị vừa phát hiện nguy cơ ngã', text: 'Đang chờ người đeo nhấn nút xác nhận an toàn trên thiết bị.', reportedAt: state.reported_at }
  }
  const pressed = events.value.find(item => item.event_type === 'sos_pressed')
  const pressedAt = Date.parse(pressed?.occurred_at || '')
  if (!pressed || !Number.isFinite(pressedAt) || now.value - pressedAt > 60000 || pressedAt - now.value > 5000) return null
  const released = events.value.some(item => item.event_type === 'sos_released' && Date.parse(item.occurred_at || '') >= pressedAt)
  return {
    level: 'check', kind: 'sos', eyebrow: 'SOS VỪA KÍCH HOẠT',
    title: 'Người đeo vừa nhấn nút SOS',
    text: released ? 'Nút đã được thả. Hãy liên hệ để xác nhận người đeo an toàn.' : 'Hãy liên hệ hoặc tới kiểm tra người đeo ngay.',
    reportedAt: pressed.occurred_at,
  }
})
const systemStatus = computed(() => {
  if (error.value && !current.value) return { tone: 'danger', title: 'Không kết nối được máy chủ', detail: error.value }
  if (!current.value) return { tone: 'neutral', title: 'Chưa có dữ liệu thiết bị', detail: 'Kiểm tra nguồn điện và kết nối mạng của Raspberry Pi.' }
  if (!isFresh.value) return { tone: 'warning', title: 'Thiết bị đang offline', detail: `Lần cuối nhận dữ liệu ${ageLabel(effectiveAge.value)}.` }
  if (activeSafetyAlert.value) return { tone: 'danger', title: activeSafetyAlert.value.eyebrow, detail: 'Cảnh báo đang hoạt động trên thiết bị.' }
  if (imuProblem.value) return { tone: 'warning', title: 'Cảm biến cần chú ý', detail: imuProblem.value }
  return { tone: 'good', title: 'Hệ thống hoạt động bình thường', detail: walkingLabel.value }
})
const notificationEnabled = computed(() => notificationsEnabled() && notificationStatus.value === 'granted')

function clearDeviceData() {
  pendingAlert = null
  latest.value = null
  history.value = []
  events.value = []
  daily.value = []
  dailyError.value = ''
  weekFetchedAt = 0
  dayFetchedAt = 0
  remoteAlert.value = { known: false, buzzer_active: false, red_led_active: false, source: 'unknown', pending: false }
}

function mergeLatestDailyTotals(snapshot) {
  if (!snapshot || typeof snapshot.date !== 'string') return
  const steps = Number(snapshot.steps)
  const distance = Number(snapshot.distance_m)
  const calories = Number(snapshot.calories_kcal)
  if (!Number.isInteger(steps) || steps < 0 || !Number.isFinite(distance) || distance < 0
      || !Number.isFinite(calories) || calories < 0) return

  const rows = daily.value.slice()
  const existingIndex = rows.findIndex(row => row.date === snapshot.date)
  const existing = existingIndex >= 0 ? rows[existingIndex] : null
  const row = {
    ...existing,
    date: snapshot.date,
    steps,
    source: snapshot.source || null,
    steps_ai: snapshot.steps_ai == null ? null : Number(snapshot.steps_ai),
    steps_algorithm: snapshot.steps_algorithm == null ? null : Number(snapshot.steps_algorithm),
    distance_m: distance,
    calories_kcal: calories,
    sessions: existing?.sessions || 1,
    complete: true,
  }
  if (existingIndex >= 0) rows[existingIndex] = row
  else {
    rows.push(row)
    rows.sort((left, right) => left.date.localeCompare(right.date))
    if (rows.length > 7) rows.splice(0, rows.length - 7)
  }
  daily.value = rows
}

async function loadProfile(id) {
  const response = await api.profile(id)
  if (id !== selectedId.value) return
  profile.value = response.profile
  profileFor.value = id
  profileForm.value = { height_cm: response.profile?.height_cm ?? '', weight_kg: response.profile?.weight_kg ?? '', step_length_m: response.profile?.step_length_m ?? '' }
}

async function checkNativeSafetyAlert(id, state, recentEvents) {
  if (!isNativeApp) return
  const event = recentEvents.find(item => ['fall_detected', 'fall_alarm', 'sos_pressed'].includes(item.event_type))
  try { await notifyActiveSafetyAlert({ deviceId: id, state, event }) }
  catch (exc) { notificationMessage.value = `Không tạo được thông báo: ${exc.message}` }
}

async function refreshAlert() {
  if (alertRunning) { alertQueued = true; return }
  const id = selectedId.value
  if (!id) return
  alertRunning = true
  const generation = dataGeneration
  try {
    const [latestResult, eventsResult] = await Promise.allSettled([api.latest(id), api.events(id)])
    if (generation !== dataGeneration || id !== selectedId.value) return
    if (eventsResult.status === 'fulfilled') events.value = eventsResult.value
    if (latestResult.status === 'rejected') {
      error.value = friendlyError(latestResult.reason, 'Không kết nối được API')
      return
    }
    const last = latestResult.value
    latest.value = last
    mergeLatestDailyTotals(last.telemetry?.daily_totals)
    const reportedAlert = last.remote_alert || { known: false, buzzer_active: false, pending: false }
    if (pendingAlert?.deviceId === id) {
      if (reportedAlert.known && Boolean(reportedAlert.buzzer_active) === pendingAlert.active) {
        commandMessage.value = pendingAlert.active ? 'Pi đã xác nhận bật cảnh báo.' : 'Pi đã xác nhận tắt cảnh báo.'
        pendingAlert = null
      } else if (Date.now() < pendingAlert.deadline) {
        reportedAlert.pending = true
        reportedAlert.pending_active = pendingAlert.active
      } else {
        commandError.value = true
        commandMessage.value = 'Chưa nhận được xác nhận từ Pi. Hãy kiểm tra trạng thái thiết bị.'
        pendingAlert = null
      }
    }
    remoteAlert.value = reportedAlert
    updatedAt.value = new Date()
    now.value = Date.now()
    error.value = ''
    loading.value = false
    if (last.device?.online && last.telemetry?.fresh) {
      void checkNativeSafetyAlert(id, reportedAlert, events.value)
    }
  } catch (exc) {
    if (generation === dataGeneration) error.value = friendlyError(exc, 'Không kết nối được API')
  } finally {
    alertRunning = false
    if (alertQueued) { alertQueued = false; void refreshAlert() }
  }
}

async function refresh() {
  if (refreshRunning) { refreshQueued = true; return }
  refreshRunning = true
  const token = ++refreshToken
  try {
    const list = await api.devices()
    if (token !== refreshToken) return
    devices.value = list
    if (!list.some(item => item.id === selectedId.value)) {
      const remembered = localStorage.getItem(DEVICE_KEY)
      selectedId.value = list.find(item => item.id === remembered)?.id || list[0]?.id || ''
      dataGeneration++
      clearDeviceData()
    }
    const id = selectedId.value
    if (!id) { clearDeviceData(); error.value = ''; return }
    void refreshAlert()
    if (profileFor.value !== id) {
      void loadProfile(id).catch(exc => {
        if (id === selectedId.value) {
          profileError.value = true
          profileMessage.value = `Không tải được hồ sơ: ${friendlyError(exc, 'lỗi API')}`
        }
      })
    }

    const needWeek = !weekFetchedAt || Date.now() - weekFetchedAt > WEEK_REFRESH_MS
    const needDay = needWeek || Date.now() - dayFetchedAt > DAY_REFRESH_MS
    const [historyResult, daysResult] = await Promise.allSettled([
      api.history(id),
      needDay ? api.dailySteps(id, needWeek ? 7 : 1) : Promise.resolve(null),
    ])
    if (token !== refreshToken || id !== selectedId.value) return
    if (historyResult.status === 'fulfilled') history.value = historyResult.value
    if (daysResult.status === 'fulfilled' && daysResult.value) {
      dailyError.value = ''
      const days = daysResult.value
      dayFetchedAt = Date.now()
      if (needWeek) { daily.value = days.days; weekFetchedAt = dayFetchedAt }
      else {
        const todayRow = days.days[0]
        const week = daily.value.slice()
        if (todayRow && week[week.length - 1]?.date === todayRow.date) week[week.length - 1] = todayRow
        else if (todayRow) { week.push(todayRow); week.shift() }
        daily.value = week
      }
      mergeLatestDailyTotals(latest.value?.telemetry?.daily_totals)
    } else if (daysResult.status === 'rejected') {
      dailyError.value = `Không tải được tổng hợp theo ngày (${friendlyError(daysResult.reason, 'lỗi API')}). Số liệu phiên vẫn được giữ.`
      dayFetchedAt = Date.now()
      if (needWeek) weekFetchedAt = dayFetchedAt
    }
  } catch (exc) {
    if (token === refreshToken) error.value = friendlyError(exc, 'Không kết nối được API')
  } finally {
    if (token === refreshToken) loading.value = false
    refreshRunning = false
    if (refreshQueued) { refreshQueued = false; void refresh() }
  }
}

function selectDevice(event) {
  selectedId.value = event.target.value
  dataGeneration++
  refreshToken++
  localStorage.setItem(DEVICE_KEY, selectedId.value)
  commandMessage.value = ''
  profileMessage.value = ''
  profile.value = null
  profileFor.value = ''
  clearDeviceData()
  logActivity('device_select', selectedId.value)
  loading.value = true
  void refreshAlert()
  void refresh()
}
const optionalNumber = value => value === '' || value === null || value === undefined ? null : Number(value)

async function saveProfile() {
  if (!selectedId.value || profileSaving.value) return
  const payload = { height_cm: optionalNumber(profileForm.value.height_cm), weight_kg: optionalNumber(profileForm.value.weight_kg), step_length_m: optionalNumber(profileForm.value.step_length_m) }
  profileError.value = false
  if (payload.height_cm === null || payload.weight_kg === null) { profileError.value = true; profileMessage.value = 'Hãy nhập chiều cao và cân nặng của người đeo.'; return }
  const id = selectedId.value
  profileSaving.value = true
  try {
    const response = await api.saveProfile(id, payload)
    logActivity('profile_update', id)
    if (id !== selectedId.value) return
    profile.value = response.profile
    profileMessage.value = 'Đã lưu trên cloud và gửi cấu hình tới thiết bị.'
  } catch (exc) { profileError.value = true; profileMessage.value = friendlyError(exc, 'Không lưu được hồ sơ.') }
  finally { profileSaving.value = false }
}

async function clearProfile() {
  if (!selectedId.value || profileSaving.value || !window.confirm('Xóa hồ sơ sẽ dừng tính quãng đường và kcal. Bạn có chắc không?')) return
  profileSaving.value = true
  try {
    await api.clearProfile(selectedId.value)
    logActivity('profile_clear', selectedId.value)
    profile.value = null
    profileForm.value = { height_cm: '', weight_kg: '', step_length_m: '' }
    profileError.value = false
    profileMessage.value = 'Đã xóa hồ sơ trên cloud và thiết bị.'
  } catch (exc) { profileError.value = true; profileMessage.value = friendlyError(exc, 'Không xóa được hồ sơ.') }
  finally { profileSaving.value = false }
}

function saveApiAddress() {
  setApiBase(apiAddress.value)
  dataGeneration++
  refreshToken++
  apiAddress.value = getApiBase()
  apiSaved.value = true
  selectedId.value = ''
  profile.value = null
  profileFor.value = ''
  clearDeviceData()
  loading.value = true
  void refresh()
  setTimeout(() => { apiSaved.value = false }, 2000)
}

async function sendRemoteAlert(active) {
  if (!selectedId.value || commandSending.value) return
  commandSending.value = true
  commandMessage.value = ''
  commandError.value = false
  try {
    const response = await api.remoteAlert(selectedId.value, active, 10)
    pendingAlert = { deviceId: selectedId.value, active, deadline: Date.now() + 12000 }
    remoteAlert.value = response.state
    commandMessage.value = active ? 'Đã gửi lệnh bật. Đang chờ Pi xác nhận.' : 'Đã gửi lệnh tắt. Đang chờ Pi xác nhận.'
    logActivity(active ? 'remote_alert_start' : 'remote_alert_stop', selectedId.value)
  } catch (exc) { commandError.value = true; commandMessage.value = friendlyError(exc, 'Không gửi được lệnh tới thiết bị.') }
  finally { commandSending.value = false }
}
function toggleRemoteAlert() { if (canToggleAlert.value && !commandSending.value) void sendRemoteAlert(!alertToggleOn.value) }

async function toggleNotifications() {
  if (!isNativeApp || notificationBusy.value) return
  notificationBusy.value = true
  notificationMessage.value = ''
  try {
    if (notificationsEnabled()) { disableNativeNotifications(); notificationMessage.value = 'Đã tắt cảnh báo native trong ứng dụng.' }
    else {
      notificationStatus.value = await enableNativeNotifications()
      notificationMessage.value = notificationStatus.value === 'granted' ? 'Đã bật thông báo ưu tiên cao cho cảnh báo ngã và SOS.' : 'Android chưa cấp quyền. Hãy bật quyền trong Cài đặt ứng dụng.'
    }
    notificationStatus.value = await notificationPermission()
  } catch (exc) { notificationMessage.value = `Không thay đổi được quyền thông báo: ${exc.message}` }
  finally { notificationBusy.value = false }
}

onMounted(async () => {
  logActivity('dashboard_view')
  void refresh()
  refreshTimer = setInterval(() => { if (!refreshRunning) void refresh() }, REFRESH_MS)
  alertTimer = setInterval(() => { if (!alertRunning) void refreshAlert() }, ALERT_REFRESH_MS)
  clockTimer = setInterval(() => { now.value = Date.now() }, 1000)
  if (isNativeApp) {
    try {
      notificationStatus.value = await notificationPermission()
      appStateHandle = await onAppResume(() => { void refreshAlert(); void refresh() })
    } catch (exc) {
      notificationMessage.value = `Không kiểm tra được quyền thông báo: ${exc.message}`
    }
  }
})
onUnmounted(() => { clearInterval(refreshTimer); clearInterval(alertTimer); clearInterval(clockTimer); appStateHandle?.remove() })
</script>

<template>
  <div class="app-shell">
    <header class="topbar">
      <button class="brand" type="button" aria-label="Về tổng quan" @click="setView('overview')"><span class="brand-mark"><AppIcon name="heart" :size="20" /></span><span>Health<strong>Watch</strong></span></button>
      <nav class="desktop-nav" aria-label="Điều hướng chính">
        <button v-for="item in navigation" :key="item.id" type="button" :class="{ active: activeView === item.id }" @click="setView(item.id)"><AppIcon :name="item.icon" :size="17" />{{ item.label }}</button>
      </nav>
      <div class="top-actions"><button class="icon-button" type="button" title="Làm mới dữ liệu" @click="refresh"><AppIcon name="refresh" :size="18" /></button><span class="last-update">{{ updatedAt ? `Cập nhật ${timeLabel(updatedAt, false)}` : 'Đang kết nối' }}</span></div>
    </header>

    <main class="content-shell">
      <section class="context-bar">
        <div class="page-title"><span class="page-icon"><AppIcon :name="navigation.find(item => item.id === activeView)?.icon || 'overview'" :size="21" /></span><div><span>Theo dõi sức khỏe</span><h1>{{ navigation.find(item => item.id === activeView)?.label }}</h1></div></div>
        <label class="device-select"><span><AppIcon name="watch" :size="16" /> Thiết bị</span><select :value="selectedId" @change="selectDevice"><option v-if="!devices.length" value="">Chưa có thiết bị</option><option v-for="item in devices" :key="item.id" :value="item.id">{{ item.name }}</option></select></label>
      </section>

      <section v-if="activeSafetyAlert" class="urgent-banner" :class="activeSafetyAlert.level" role="alert" aria-live="assertive"><span class="urgent-icon"><AppIcon name="alert" :size="30" /></span><div class="urgent-copy"><span class="urgent-eyebrow">{{ activeSafetyAlert.eyebrow }}<span v-if="activeSafetyAlert.reportedAt"> · {{ timeLabel(activeSafetyAlert.reportedAt, false) }}</span></span><strong>{{ activeSafetyAlert.title }}</strong><p>{{ activeSafetyAlert.text }}</p></div><button type="button" @click="setView('alerts')">Xem và xử lý <AppIcon name="chevron" :size="17" /></button></section>
      <section class="system-strip" :class="systemStatus.tone" aria-live="polite"><span class="status-indicator"><i></i></span><div><strong>{{ systemStatus.title }}</strong><span>{{ systemStatus.detail }}</span></div><span v-if="current" class="system-meta">Nhận lúc {{ timeLabel(current.received_at) }}</span></section>
      <div v-if="error && current" class="inline-notice warning"><AppIcon name="info" :size="18" /> Mất kết nối API: đang giữ số liệu gần nhất. {{ error }}</div>
      <div v-else-if="loading && !current" class="loading-card"><span class="spinner"></span><strong>Đang kết nối hệ thống…</strong></div>

      <div v-if="dailyError && ['overview', 'activity'].includes(activeView)" class="inline-notice warning" role="status"><AppIcon name="info" :size="18" /> {{ dailyError }}</div>
      <div v-if="hasPartialDays && ['overview', 'activity'].includes(activeView)" class="inline-notice warning" role="status"><AppIcon name="info" :size="18" /> Một số ngày thiếu mốc dữ liệu để tính đủ mọi phiên. Số hiển thị có thể thấp hơn thực tế; bản tin gốc vẫn còn trên cloud.</div>
      <div v-if="today?.source === 'ai' && today.steps_algorithm > today.steps && ['overview', 'activity'].includes(activeView)" class="inline-notice" role="note"><AppIcon name="info" :size="18" /> Hôm nay thuật toán ghi nhận {{ today.steps_algorithm.toLocaleString('vi-VN') }} bước thô; AI xác nhận {{ today.steps.toLocaleString('vi-VN') }} bước đi bộ. Hai số được giữ riêng để bạn đối chiếu.</div>

      <template v-if="activeView === 'overview'">
        <section class="hero-grid">
          <article class="vital-card heart-vital"><div class="card-top"><span class="metric-symbol heart"><AppIcon name="heart" :size="20" /></span><span>Nhịp tim hiện tại</span><i :class="{ live: current?.finger_present && isFresh }"></i></div><div class="primary-value"><strong>{{ isFresh && current?.heart_rate_bpm != null ? current.heart_rate_bpm : '--' }}</strong><span>BPM</span></div><p>{{ current?.finger_present && isFresh ? 'Đang nhận tín hiệu từ ngón tay' : 'Đặt ngón tay lên cảm biến để đo' }}</p><svg class="sparkline" viewBox="0 0 100 52" preserveAspectRatio="none" aria-label="Xu hướng nhịp tim gần đây"><path d="M0 49H100" /><polyline v-if="heartPoints" :points="heartPoints" /></svg></article>
          <article class="vital-card"><div class="card-top"><span class="metric-symbol steps"><AppIcon name="steps" :size="20" /></span><span>Bước chân hôm nay</span></div><div class="primary-value"><strong>{{ today?.sessions ? today.steps.toLocaleString('vi-VN') : '--' }}</strong><span>bước</span></div><p>{{ stepSourceLabel }}</p><span class="live-chip" :class="{ active: current?.walking && isFresh }">{{ walkingLabel }}</span></article>
          <article class="vital-card compact-vital"><div class="card-top"><span class="metric-symbol route"><AppIcon name="route" :size="20" /></span><span>Quãng đường</span></div><div class="primary-value small"><strong>{{ today?.sessions && today?.distance_m != null ? (today.distance_m / 1000).toFixed(2) : '--' }}</strong><span>km</span></div><p>{{ distanceBasisLabel }}</p></article>
          <article class="vital-card compact-vital"><div class="card-top"><span class="metric-symbol flame"><AppIcon name="flame" :size="20" /></span><span>Năng lượng</span></div><div class="primary-value small"><strong>{{ today?.sessions && today?.calories_kcal != null ? Math.round(today.calories_kcal) : '--' }}</strong><span>kcal</span></div><p>{{ profile || today?.calories_kcal != null ? 'Ước tính theo cân nặng và vận động' : 'Thêm hồ sơ để bắt đầu ước tính' }}</p></article>
        </section>
        <section class="overview-lower">
          <article class="panel week-panel"><div class="panel-heading"><div><span class="section-kicker">7 ngày gần nhất</span><h2>Hoạt động mỗi ngày</h2></div><button type="button" class="text-button" @click="setView('activity')">Xem chi tiết <AppIcon name="chevron" :size="15" /></button></div><div v-if="daily.length" class="mini-week-chart"><div v-for="day in daily" :key="day.date" class="mini-bar"><span class="bar-number">{{ day.sessions ? day.steps.toLocaleString('vi-VN') : '—' }}</span><span class="bar-track"><i :style="{ height: `${Math.max(day.steps ? 5 : 0, Math.round(day.steps / weekMax * 100))}%` }"></i></span><span>{{ dayLabel(day.date) }}</span></div></div><p v-else class="empty-state">Chưa có dữ liệu hoạt động trong tuần.</p></article>
          <article class="panel action-panel" :class="{ 'has-urgent-alert': activeSafetyAlert }"><div class="panel-heading"><div><span class="section-kicker">Trạng thái</span><h2>Cảnh báo thiết bị</h2></div><span class="round-status" :class="{ active: remoteAlert.buzzer_active }"><i></i></span></div><div class="alert-summary"><span class="alert-summary-icon"><AppIcon name="bell" :size="24" /></span><div><strong>{{ alertStateLabel }}</strong><p>Trạng thái được chính Raspberry Pi xác nhận qua MQTT.</p></div></div><button type="button" class="primary-button full" @click="setView('alerts')">{{ activeSafetyAlert ? 'Xem cảnh báo ngay' : 'Mở trung tâm cảnh báo' }}</button></article>
        </section>
        <section class="quick-health"><div><AppIcon name="shield" :size="20" /><span><strong>Dữ liệu mới</strong>{{ isFresh ? 'Đang đồng bộ trực tiếp' : 'Đang hiển thị lần đo cuối' }}</span></div><div><AppIcon name="activity" :size="20" /><span><strong>Cảm biến chuyển động</strong>{{ current?.imu_status === 'ok' ? 'Hoạt động bình thường' : (imuProblem || 'Chưa có trạng thái') }}</span></div><div><AppIcon name="user" :size="20" /><span><strong>Hồ sơ người đeo</strong>{{ profile ? 'Đã lưu' : 'Chưa thiết lập' }}</span></div></section>
      </template>

      <template v-else-if="activeView === 'activity'">
        <section class="page-heading"><div><span class="section-kicker">Phân tích vận động</span><h2>Xu hướng hoạt động</h2><p>Theo dõi bước chân, quãng đường và năng lượng theo ngày.</p></div></section>
        <section class="activity-summary"><div><span>Hôm nay</span><strong>{{ today?.sessions ? today.steps.toLocaleString('vi-VN') : '—' }}</strong><small>bước</small></div><div><span>Quãng đường</span><strong>{{ today?.sessions && today?.distance_m != null ? (today.distance_m / 1000).toFixed(2) : '—' }}</strong><small>km</small></div><div><span>Năng lượng</span><strong>{{ today?.sessions && today?.calories_kcal != null ? Math.round(today.calories_kcal) : '—' }}</strong><small>kcal</small></div><div><span>Nhịp đi hiện tại</span><strong>{{ isFresh && current?.cadence_spm ? Math.round(current.cadence_spm) : '—' }}</strong><small>bước/phút</small></div></section>
        <article class="panel full-panel"><div class="panel-heading"><div><span class="section-kicker">Bảy ngày</span><h2>Bước chân theo ngày</h2></div><span class="data-source">{{ stepSourceLabel }}</span></div><div v-if="daily.length" class="large-week-chart"><div v-for="day in daily" :key="day.date" class="large-bar"><span class="bar-number">{{ day.sessions ? day.steps.toLocaleString('vi-VN') : '—' }}</span><span class="bar-track"><i :class="day.source" :style="{ height: `${Math.max(day.steps ? 4 : 0, Math.round(day.steps / weekMax * 100))}%` }"></i></span><span>{{ dayLabel(day.date) }}</span></div></div><p v-else class="empty-state">Chưa có dữ liệu hoạt động.</p></article>
        <StepComparison :daily="daily" :history="history" :current="current" :fresh="isFresh" />
      </template>

      <template v-else-if="activeView === 'alerts'">
        <section class="page-heading"><div><span class="section-kicker">An toàn người đeo</span><h2>Trung tâm cảnh báo</h2><p>Kiểm tra trạng thái, thử còi từ xa và theo dõi sự kiện ngã hoặc SOS.</p></div></section>
        <section class="alerts-layout">
          <article class="panel alert-control-panel" :class="{ 'has-urgent-alert': activeSafetyAlert }"><div class="alert-visual" :class="{ active: remoteAlert.buzzer_active || remoteAlert.red_led_active }"><span><AppIcon name="bell" :size="34" /></span><i></i></div><div class="alert-control-copy"><span class="section-kicker">Còi và đèn đỏ</span><h2>{{ alertStateLabel }}</h2><p>{{ activeSafetyAlert?.kind === 'sos' && activeSafetyAlert.level === 'check' ? 'SOS vừa được kích hoạt. Hãy xác nhận người đeo an toàn.' : activeSafetyAlert ? 'Hãy kiểm tra người đeo. Cảnh báo ngã/SOS phải được xác nhận trên thiết bị.' : 'Bật thử cảnh báo trong 10 giây khi thiết bị đang trực tuyến.' }}</p></div><button type="button" role="switch" class="control-switch" :class="{ on: alertToggleOn }" :aria-checked="alertToggleOn" :disabled="!canToggleAlert || commandSending" @click="toggleRemoteAlert"><span><i></i></span><strong>{{ commandSending ? 'Đang gửi…' : (alertToggleOn ? 'Tắt cảnh báo' : 'Bật thử 10 giây') }}</strong></button><small v-if="commandMessage" :class="{ error: commandError }">{{ commandMessage }}</small><small v-else-if="alertLockedReason" class="error">{{ alertLockedReason }}</small></article>
          <article v-if="isNativeApp" class="panel notification-panel"><div class="notification-icon"><AppIcon name="bell" :size="24" /></div><div><span class="section-kicker">Android native</span><h2>Thông báo ngã và SOS</h2><p>Thông báo ưu tiên cao, có âm báo và rung khi ứng dụng đang mở và nhận cảnh báo từ thiết bị.</p></div><button type="button" class="secondary-button" :disabled="notificationBusy" @click="toggleNotifications">{{ notificationEnabled ? 'Đang bật · Tắt' : 'Bật thông báo' }}</button><small v-if="notificationMessage">{{ notificationMessage }}</small><small v-else>Quyền Android: {{ notificationStatus === 'granted' ? 'đã cấp' : 'chưa cấp' }}. Cảnh báo khi ứng dụng đóng cần dịch vụ push phía server.</small></article>
          <article class="panel timeline-panel"><div class="panel-heading"><div><span class="section-kicker">Sự kiện gần đây</span><h2>Ngã và SOS trong phiên này</h2></div><span class="count-badge">{{ events.length }}</span></div><ol v-if="events.length" class="event-timeline"><li v-for="item in events" :key="item.event_id" :class="[item.event_type, { 'latest-event': item === events[0] }]"><span class="timeline-dot"><AppIcon :name="item.event_type.includes('cancel') || item.event_type.includes('acknowledged') || item.event_type.includes('released') ? 'check' : 'alert'" :size="15" /></span><div><strong>{{ eventLabels[item.event_type] || item.event_type }}</strong><time>{{ timeLabel(item.occurred_at || item.received_at) }}</time></div></li></ol><div v-else class="empty-block"><span><AppIcon name="shield" :size="28" /></span><strong>Chưa có sự kiện trong phiên này</strong><p>Sự kiện ngã hoặc SOS sẽ xuất hiện tại đây sau khi Pi gửi dữ liệu mới.</p></div></article>
          <aside class="safety-note"><AppIcon name="info" :size="20" /><p><strong>Hướng dẫn xử lý:</strong> Khi có báo động ngã, hãy liên hệ hoặc tới kiểm tra người đeo. Hệ thống hỗ trợ theo dõi và có thể báo nhầm; không thay thế thiết bị y tế hay dịch vụ cấp cứu.</p></aside>
        </section>
      </template>

      <template v-else-if="activeView === 'profile'">
        <section class="page-heading"><div><span class="section-kicker">Cá nhân hóa phép tính</span><h2>Hồ sơ người đeo</h2><p>Dùng để ước tính chiều dài bước, quãng đường và năng lượng vận động.</p></div></section>
        <section class="profile-layout">
          <article class="panel profile-card"><div class="profile-status"><span :class="{ complete: profile }"><AppIcon :name="profile ? 'check' : 'user'" :size="20" /></span><div><strong>{{ profile ? 'Hồ sơ đã lưu' : 'Hồ sơ chưa hoàn tất' }}</strong><p>{{ profile?.updated_at ? `Cập nhật ${timeLabel(profile.updated_at)}` : 'Nhập số đo thật của người đeo.' }}</p></div></div><form class="profile-form" @submit.prevent="saveProfile"><label><span>Chiều cao <small>Bắt buộc</small></span><div class="input-unit"><input v-model="profileForm.height_cm" type="number" inputmode="decimal" min="100" max="230" step="0.1" required /><b>cm</b></div><em>Từ 100 đến 230 cm</em></label><label><span>Cân nặng <small>Bắt buộc</small></span><div class="input-unit"><input v-model="profileForm.weight_kg" type="number" inputmode="decimal" min="25" max="250" step="0.1" required /><b>kg</b></div><em>Từ 25 đến 250 kg</em></label><label class="wide"><span>Chiều dài bước tự đo <small>Tùy chọn</small></span><div class="input-unit"><input v-model="profileForm.step_length_m" type="number" inputmode="decimal" min="0.25" max="1.3" step="0.01" placeholder="Để trống để ước tính theo chiều cao" /><b>m</b></div><em>Đo quãng đường 20 bước rồi chia cho 20 để có kết quả tốt hơn.</em></label><div class="form-actions wide"><button type="submit" class="primary-button" :disabled="!selectedId || profileSaving">{{ profileSaving ? 'Đang lưu…' : 'Lưu và đồng bộ' }}</button><button v-if="profile" type="button" class="danger-button" :disabled="profileSaving" @click="clearProfile">Xóa hồ sơ</button></div></form><p v-if="profileMessage" class="form-message" :class="{ error: profileError }"><AppIcon :name="profileError ? 'alert' : 'check'" :size="17" />{{ profileMessage }}</p></article>
          <aside class="profile-info"><article class="info-card"><span><AppIcon name="route" :size="21" /></span><div><strong>Quãng đường</strong><p>Số bước × chiều dài mỗi bước. Nếu chưa tự đo, hệ thống ước tính theo chiều cao.</p></div></article><article class="info-card"><span><AppIcon name="flame" :size="21" /></span><div><strong>Năng lượng</strong><p>Ước tính từ quãng đường, cân nặng và loại vận động đi/chạy.</p></div></article><article class="privacy-card"><AppIcon name="shield" :size="20" /><p>Hồ sơ được lưu trên AWS IoT. Pi sẽ nhận và áp dụng khi có kết nối để tính toán.</p></article></aside>
        </section>
        <article v-if="isNativeApp" class="panel api-settings"><div><span class="section-kicker">Kết nối ứng dụng</span><h2>Địa chỉ API</h2><p>Dùng HTTPS cloud hoặc địa chỉ IP LAN khi chạy backend trên máy tính.</p></div><div class="api-input"><input v-model="apiAddress" type="url" inputmode="url" placeholder="https://api.example.com" aria-label="Địa chỉ API" /><button type="button" class="secondary-button" @click="saveApiAddress">{{ apiSaved ? 'Đã lưu' : 'Lưu kết nối' }}</button></div></article>
      </template>

      <footer class="app-footer"><span><AppIcon name="heart" :size="15" /> Health Watch</span><p>Hỗ trợ theo dõi sức khỏe, không phải thiết bị y tế. Quãng đường và kcal là giá trị ước tính.</p></footer>
    </main>

    <nav class="mobile-nav" aria-label="Điều hướng ứng dụng"><button v-for="item in navigation" :key="item.id" type="button" :class="{ active: activeView === item.id, urgent: item.id === 'alerts' && activeSafetyAlert }" @click="setView(item.id)"><AppIcon :name="item.icon" :size="21" /><span>{{ item.label }}</span><i v-if="item.id === 'alerts' && activeSafetyAlert"></i></button></nav>
  </div>
</template>
