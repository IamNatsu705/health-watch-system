<script setup>
defineProps({
  name: { type: String, required: true },
  size: { type: [Number, String], default: 20 },
})
</script>

<template>
  <svg class="app-icon" :width="size" :height="size" viewBox="0 0 24 24" fill="none" aria-hidden="true">
    <path v-if="name === 'heart'" d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1.1-1.1a5.5 5.5 0 0 0-7.8 7.8l1.1 1.1L12 21l7.8-7.5 1.1-1.1a5.5 5.5 0 0 0-.1-7.8Z" />
    <path v-else-if="name === 'overview'" d="M4 13h6V4H4v9Zm0 7h6v-4H4v4Zm10 0h6v-9h-6v9Zm0-16v4h6V4h-6Z" />
    <path v-else-if="name === 'activity'" d="M3 12h4l2.2-6 4.2 12 2.2-6H21" />
    <path v-else-if="name === 'alert'" d="M10.3 4.1 2.4 18a1.6 1.6 0 0 0 1.4 2.4h16.4a1.6 1.6 0 0 0 1.4-2.4L13.7 4.1a2 2 0 0 0-3.4 0ZM12 9v4m0 3.2v.1" />
    <path v-else-if="name === 'logs'" d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01" />
    <path v-else-if="name === 'user'" d="M20 21a8 8 0 0 0-16 0m8-9a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9Z" />
    <path v-else-if="name === 'watch'" d="m9 2-1 4m7-4 1 4M9 22l-1-4m7 4 1-4M7 6h10a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Zm5 3v3l2 1" />
    <path v-else-if="name === 'steps'" d="M8.4 14.2c1.5 1.1 2 3 1.1 4.2-.9 1.2-2.8 1.2-4.3.1-1.5-1.1-2-3-1.1-4.2.9-1.2 2.8-1.2 4.3-.1Zm7.2-8.7c1.3-.8 3.2.1 4.2 1.9 1 1.9.7 4-.6 4.7-1.3.8-3.2-.1-4.2-1.9-1-1.8-.7-3.9.6-4.7Z" />
    <path v-else-if="name === 'route'" d="M5 19a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm14-8a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM7.5 14.5c2-5 4.5-1 7-6" />
    <path v-else-if="name === 'flame'" d="M13.4 2.7c.6 4.2-2.8 5-2.2 8.1.4 1.8 2.1 2.4 3.3 1.1 1-1 .9-2.4.7-3.4 2.5 1.7 4 4.1 3.5 7a6.8 6.8 0 0 1-13.4-.2c-.3-3.1 1.4-5.7 4.1-7.7-.2 2.2.4 3.2 1.1 3.5-.8-4 1.4-6.3 2.9-8.4Z" />
    <path v-else-if="name === 'bell'" d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9Zm-8 12h4" />
    <path v-else-if="name === 'refresh'" d="M20 6v5h-5M4 18v-5h5m10.2-4A8 8 0 0 0 6 5.3L4 7m16 10-2 1.7A8 8 0 0 1 4.8 16" />
    <path v-else-if="name === 'settings'" d="M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Zm7.4-3.5c0-.5-.1-1-.2-1.5l2-1.5-2-3.4-2.4 1a8 8 0 0 0-2.6-1.5L14 2.5h-4l-.4 2.6A8 8 0 0 0 7 6.6l-2.4-1-2 3.4 2 1.5a8 8 0 0 0 0 3l-2 1.5 2 3.4 2.4-1a8 8 0 0 0 2.6 1.5l.4 2.6h4l.4-2.6a8 8 0 0 0 2.6-1.5l2.4 1 2-3.4-2-1.5c.1-.5.2-1 .2-1.5Z" />
    <path v-else-if="name === 'shield'" d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10Zm-3-10 2 2 4-5" />
    <path v-else-if="name === 'wifi'" d="M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M12 20h.01M2 9a14 14 0 0 1 20 0" />
    <path v-else-if="name === 'info'" d="M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20Zm0-11v6m0-10h.01" />
    <path v-else-if="name === 'check'" d="m5 12 4 4L19 6" />
    <path v-else-if="name === 'close'" d="m6 6 12 12M18 6 6 18" />
    <path v-else-if="name === 'chevron'" d="m9 18 6-6-6-6" />
    <path v-else d="M4 12h16" />
  </svg>
</template>

<style scoped>
.app-icon { display: block; flex: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
</style>
