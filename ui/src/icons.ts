/**
 * Exact Antigravity icon set: Material Symbols (Google Symbols) with the same
 * geometry as the native Antigravity UI (viewBox "0 -960 960 960", fill currentColor).
 * Path data is taken from the native icon sources, not redrawn.
 */

const MS = (body: string, size = 14, cls = "ag-ico") =>
  `<svg class="${cls}" width="${size}" height="${size}" viewBox="0 -960 960 960" fill="currentColor" aria-hidden="true">${body}</svg>`;

const P = {
  add: "M440-440H200v-80h240v-240h80v240h240v80H520v240h-80v-240Z",
  alternate_email: "M480-80q-83 0-156-31.5T197-197q-54-54-85.5-127T80-480q0-83 31.5-156T197-763q54-54 127-85.5T480-880q83 0 156 31.5T763-763q54 54 85.5 127T880-480v58q0 59-40.5 100.5T740-280q-35 0-66-15t-52-43q-29 29-65.5 43.5T480-280q-83 0-141.5-58.5T280-480q0-83 58.5-141.5T480-680q83 0 141.5 58.5T680-480v58q0 26 17 44t43 18q26 0 43-18t17-44v-58q0-134-93-227t-227-93q-134 0-227 93t-93 227q0 134 93 227t227 93h200v80H480Zm0-280q50 0 85-35t35-85q0-50-35-85t-85-35q-50 0-85 35t-35 85q0 50 35 85t85 35Z",
  arrow_downward: "M440-800v487L216-537l-56 57 320 320 320-320-56-57-224 224v-487h-80Z",
  arrow_forward: "M647-440H160v-80h487L423-744l57-56 320 320-320 320-57-56 224-224Z",
  attach_file: "M720-330q0 104-73 177T470-80q-104 0-177-73t-73-177v-370q0-75 52.5-127.5T400-880q75 0 127.5 52.5T580-700v350q0 46-32 78t-78 32q-46 0-78-32t-32-78v-370h80v370q0 13 8.5 21.5T470-320q13 0 21.5-8.5T500-350v-350q-1-42-29.5-71T400-800q-42 0-71 29t-29 71v370q-1 71 49 120.5T470-160q70 0 119-49.5T640-330v-390h80v390Z",
  auto_awesome: "m760-600-50-110-110-50 110-50 50-110 50 110 110 50-110 50-50 110Zm0 560-50-110-110-50 110-50 50-110 50 110 110 50-110 50-50 110ZM360-160 260-380 40-480l220-100 100-220 100 220 220 100-220 100-100 220Zm0-194 40-86 86-40-86-40-40-86-40 86-86 40 86 40 40 86Zm0-126Z",
  build: "M686-132 444-376q-20 8-40.5 12t-43.5 4q-100 0-170-70t-70-170q0-36 10-68.5t28-61.5l146 146 72-72-146-146q29-18 61.5-28t68.5-10q100 0 170 70t70 170q0 23-4 43.5T584-516l244 242q12 12 12 29t-12 29l-84 84q-12 12-29 12t-29-12Zm29-85 27-27-256-256q18-20 26-46.5t8-53.5q0-60-38.5-104.5T386-758l74 74q12 12 12 28t-12 28L332-500q-12 12-28 12t-28-12l-74-74q9 57 53.5 95.5T360-440q26 0 52-8t47-25l256 256ZM472-488Z",
  cancel: "m336-280 144-144 144 144 56-56-144-144 144-144-56-56-144 144-144-144-56 56 144 144-144 144 56 56ZM480-80q-83 0-156-31.5T197-197q-54-54-85.5-127T80-480q0-83 31.5-156T197-763q54-54 127-85.5T480-880q83 0 156 31.5T763-763q54 54 85.5 127T880-480q0 83-31.5 156T763-197q-54 54-127 85.5T480-80Zm0-80q134 0 227-93t93-227q0-134-93-227t-227-93q-134 0-227 93t-93 227q0 134 93 227t227 93Zm0-320Z",
  check: "M382-240 154-468l57-57 171 171 367-367 57 57-424 424Z",
  check_circle: "m424-296 282-282-56-56-226 226-114-114-56 56 170 170Zm56 216q-83 0-156-31.5T197-197q-54-54-85.5-127T80-480q0-83 31.5-156T197-763q54-54 127-85.5T480-880q83 0 156 31.5T763-763q54 54 85.5 127T880-480q0 83-31.5 156T763-197q-54 54-127 85.5T480-80Zm0-80q134 0 227-93t93-227q0-134-93-227t-227-93q-134 0-227 93t-93 227q0 134 93 227t227 93Zm0-320Z",
  chevron_left: "M560-240 320-480l240-240 56 56-184 184 184 184-56 56Z",
  chevron_right: "M504-480 320-664l56-56 240 240-240 240-56-56 184-184Z",
  close: "m256-200-56-56 224-224-224-224 56-56 224 224 224-224 56 56-224 224 224 224-56 56-224-224-224 224Z",
  content_copy: "M360-240q-33 0-56.5-23.5T280-320v-480q0-33 23.5-56.5T360-880h360q33 0 56.5 23.5T800-800v480q0 33-23.5 56.5T720-240H360Zm0-80h360v-480H360v480ZM200-80q-33 0-56.5-23.5T120-160v-560h80v560h440v80H200Zm160-240v-480 480Z",
  difference: "M500-520h80v-80h80v-80h-80v-80h-80v80h-80v80h80v80Zm-80 160h240v-80H420v80ZM320-200q-33 0-56.5-23.5T240-280v-560q0-33 23.5-56.5T320-920h280l240 240v400q0 33-23.5 56.5T760-200H320Zm0-80h440v-360L560-840H320v560ZM160-40q-33 0-56.5-23.5T80-120v-560h80v560h440v80H160Zm160-240v-560 560Z",
  draft: "M240-80q-33 0-56.5-23.5T160-160v-640q0-33 23.5-56.5T240-880h320l240 240v480q0 33-23.5 56.5T720-80H240Zm280-520v-200H240v640h480v-440H520ZM240-800v200-200 640-640Z",
  expand_more: "M480-345 240-585l56-56 184 184 184-184 56 56-240 240Z",
  explore: "m300-300 280-80 80-280-280 80-80 280Zm180-120q-25 0-42.5-17.5T420-480q0-25 17.5-42.5T480-540q25 0 42.5 17.5T540-480q0 25-17.5 42.5T480-420Zm0 340q-83 0-156-31.5T197-197q-54-54-85.5-127T80-480q0-83 31.5-156T197-763q54-54 127-85.5T480-880q83 0 156 31.5T763-763q54 54 85.5 127T880-480q0 83-31.5 156T763-197q-54 54-127 85.5T480-80Zm0-80q133 0 226.5-93.5T800-480q0-133-93.5-226.5T480-800q-133 0-226.5 93.5T160-480q0 133 93.5 226.5T480-160Zm0-320Z",
  folder: "M160-160q-33 0-56.5-23.5T80-240v-480q0-33 23.5-56.5T160-800h240l80 80h320q33 0 56.5 23.5T880-640v400q0 33-23.5 56.5T800-160H160Zm0-80h640v-400H447l-80-80H160v480Zm0 0v-480 480Z",
  info: "M440-280h80v-240h-80v240Zm68.5-331.5Q520-623 520-640t-11.5-28.5Q497-680 480-680t-28.5 11.5Q440-657 440-640t11.5 28.5Q463-600 480-600t28.5-11.5ZM480-80q-83 0-156-31.5T197-197q-54-54-85.5-127T80-480q0-83 31.5-156T197-763q54-54 127-85.5T480-880q83 0 156 31.5T763-763q54 54 85.5 127T880-480q0 83-31.5 156T763-197q-54 54-127 85.5T480-80Zm0-80q134 0 227-93t93-227q0-134-93-227t-227-93q-134 0-227 93t-93 227q0 134 93 227t227 93Zm0-320Z",
  language: "M325-111.5q-73-31.5-127.5-86t-86-127.5Q80-398 80-480.5t31.5-155q31.5-72.5 86-127t127.5-86Q398-880 480.5-880t155 31.5q72.5 31.5 127 86t86 127Q880-563 880-480.5T848.5-325q-31.5 73-86 127.5t-127 86Q563-80 480.5-80T325-111.5ZM480-162q26-36 45-75t31-83H404q12 44 31 83t45 75Zm-104-16q-18-33-31.5-68.5T322-320H204q29 50 72.5 87t99.5 55Zm208 0q56-18 99.5-55t72.5-87H638q-9 38-22.5 73.5T584-178ZM170-400h136q-3-20-4.5-39.5T300-480q0-21 1.5-40.5T306-560H170q-5 20-7.5 39.5T160-480q0 21 2.5 40.5T170-400Zm216 0h188q3-20 4.5-39.5T580-480q0-21-1.5-40.5T574-560H386q-3 20-4.5 39.5T380-480q0 21 1.5 40.5T386-400Zm268 0h136q5-20 7.5-39.5T800-480q0-21-2.5-40.5T790-560H654q3 20 4.5 39.5T660-480q0 21-1.5 40.5T654-400Zm-16-240h118q-29-50-72.5-87T584-782q18 33 31.5 68.5T638-640Zm-234 0h152q-12-44-31-83t-45-75q-26 36-45 75t-31 83Zm-200 0h118q9-38 22.5-73.5T376-782q-56 18-99.5 55T204-640Z",
  layers: "M480-118 120-398l66-50 294 228 294-228 66 50-360 280Zm0-202L120-600l360-280 360 280-360 280Zm0-280Zm0 178 230-178-230-178-230 178 230 178Z",
  list: "M280-600v-80h560v80H280Zm0 160v-80h560v80H280Zm0 160v-80h560v80H280ZM160-600q-17 0-28.5-11.5T120-640q0-17 11.5-28.5T160-680q17 0 28.5 11.5T200-640q0 17-11.5 28.5T160-600Zm0 160q-17 0-28.5-11.5T120-480q0-17 11.5-28.5T160-520q17 0 28.5 11.5T200-480q0 17-11.5 28.5T160-440Zm0 160q-17 0-28.5-11.5T120-320q0-17 11.5-28.5T160-360q17 0 28.5 11.5T200-320q0 17-11.5 28.5T160-280Z",
  lock: "M240-80q-33 0-56.5-23.5T160-160v-400q0-33 23.5-56.5T240-640h40v-80q0-83 58.5-141.5T480-920q83 0 141.5 58.5T680-720v80h40q33 0 56.5 23.5T800-560v400q0 33-23.5 56.5T720-80H240Zm0-80h480v-400H240v400Zm240-120q33 0 56.5-23.5T560-360q0-33-23.5-56.5T480-440q-33 0-56.5 23.5T400-360q0 33 23.5 56.5T480-280ZM360-640h240v-80q0-50-35-85t-85-35q-50 0-85 35t-35 85v80ZM240-160v-400 400Z",
  monitoring: "M120-120v-80l80-80v160h-80Zm160 0v-240l80-80v320h-80Zm160 0v-320l80 81v239h-80Zm160 0v-239l80-80v319h-80Zm160 0v-400l80-80v480h-80ZM120-327v-113l280-280 160 160 280-280v113L560-447 400-607 120-327Z",
  open_in_new: "M200-120q-33 0-56.5-23.5T120-200v-560q0-33 23.5-56.5T200-840h280v80H200v560h560v-280h80v280q0 33-23.5 56.5T760-120H200Zm188-212-56-56 372-372H560v-80h280v280h-80v-144L388-332Z",
  progress_activity: "M325-111.5q-73-31.5-127.5-86t-86-127.5Q80-398 80-480.5t31.5-155q31.5-72.5 86-127t127.5-86Q398-880 480-880q17 0 28.5 11.5T520-840q0 17-11.5 28.5T480-800q-133 0-226.5 93.5T160-480q0 133 93.5 226.5T480-160q133 0 226.5-93.5T800-480q0-17 11.5-28.5T840-520q17 0 28.5 11.5T880-480q0 82-31.5 155t-86 127.5q-54.5 54.5-127 86T480.5-80Q398-80 325-111.5Z",
  search: "M784-120 532-372q-30 24-69 38t-83 14q-109 0-184.5-75.5T120-580q0-109 75.5-184.5T380-840q109 0 184.5 75.5T640-580q0 44-14 83t-38 69l252 252-56 56ZM380-400q75 0 127.5-52.5T560-580q0-75-52.5-127.5T380-760q-75 0-127.5 52.5T200-580q0 75 52.5 127.5T380-400Z",
  shield: "M480-80q-139-35-229.5-159.5T160-516v-244l320-120 320 120v244q0 152-90.5 276.5T480-80Zm0-84q104-33 172-132t68-220v-189l-240-90-240 90v189q0 121 68 220t172 132Zm0-316Z",
  side_navigation: "M200-120q-33 0-56.5-23.5T120-200v-560q0-33 23.5-56.5T200-840h560q33 0 56.5 23.5T840-760v560q0 33-23.5 56.5T760-120H200Zm280-80h280v-560H480v560Z",
  smart_toy: "M160-360q-50 0-85-35t-35-85q0-50 35-85t85-35v-80q0-33 23.5-56.5T240-760h120q0-50 35-85t85-35q50 0 85 35t35 85h120q33 0 56.5 23.5T800-680v80q50 0 85 35t35 85q0 50-35 85t-85 35v160q0 33-23.5 56.5T720-120H240q-33 0-56.5-23.5T160-200v-160Zm242.5-97.5Q420-475 420-500t-17.5-42.5Q385-560 360-560t-42.5 17.5Q300-525 300-500t17.5 42.5Q335-440 360-440t42.5-17.5Zm240 0Q660-475 660-500t-17.5-42.5Q625-560 600-560t-42.5 17.5Q540-525 540-500t17.5 42.5Q575-440 600-440t42.5-17.5ZM320-280h320v-80H320v80Zm-80 80h480v-480H240v480Zm240-240Z",
  speed: "M418-340q24 24 62 23.5t56-27.5l224-336-336 224q-27 18-28.5 55t22.5 61Zm62-460q59 0 113.5 16.5T696-734l-76 48q-33-17-68.5-25.5T480-720q-133 0-226.5 93.5T160-400q0 42 11.5 83t32.5 77h552q23-38 33.5-79t10.5-85q0-36-8.5-70T766-540l48-76q30 47 47.5 100T880-406q1 57-13 109t-41 99q-11 18-30 28t-40 10H204q-21 0-40-10t-30-28q-26-45-40-95.5T80-400q0-83 31.5-155.5t86-127Q252-737 325-768.5T480-800Zm7 313Z",
  stop: "M320-640v320-320Zm-80 400v-480h480v480H240Zm80-80h320v-320H320v320Z",
  terminal: "M160-160q-33 0-56.5-23.5T80-240v-480q0-33 23.5-56.5T160-800h640q33 0 56.5 23.5T880-720v480q0 33-23.5 56.5T800-160H160Zm0-80h640v-400H160v400Zm140-40-56-56 103-104-104-104 57-56 160 160-160 160Zm180 0v-80h240v80H480Z",
  visibility: "M480-320q75 0 127.5-52.5T660-500q0-75-52.5-127.5T480-680q-75 0-127.5 52.5T300-500q0 75 52.5 127.5T480-320Zm0-72q-45 0-76.5-31.5T372-500q0-45 31.5-76.5T480-608q45 0 76.5 31.5T588-500q0 45-31.5 76.5T480-392Zm0 192q-146 0-266-81.5T40-500q54-137 174-218.5T480-800q146 0 266 81.5T920-500q-54 137-174 218.5T480-200Zm0-300Zm0 220q113 0 207.5-59.5T832-500q-50-101-144.5-160.5T480-720q-113 0-207.5 59.5T128-500q50 101 144.5 160.5T480-280Z",
  warning: "m40-120 440-760 440 760H40Zm138-80h604L480-720 178-200Zm330.5-51.5Q520-263 520-280t-11.5-28.5Q497-320 480-320t-28.5 11.5Q440-297 440-280t11.5 28.5Q463-240 480-240t28.5-11.5ZM440-360h80v-200h-80v200Zm40-100Z",
  permissions: "M502.92-344.77q9.38-9.38 9.38-22.92t-9.38-22.92T480-400t-22.92,9.38t-9.38,22.92t9.38,22.92T480-335.39t22.92-9.38ZM450-471.54h60V-664.61H450v193.08Zm30,370.77Q350.23-136.16 265.12-253.54T180-516V-746.15L480-858.46L780-746.15V-516q0,145.08-85.11,262.46T480-100.77ZM480-164q104-33 172-132t68-220V-705L480-794.62L240-705v189q0,121 68,220T480-164Zm0-315.62Z",
} as const;

export const icons = {
  /** Exact symmetric 6-lobe Codex cloud-terminal outline mark for empty home screen */
  codexCloud: (size = 46) =>
    `<svg class="ag-ico ag-codex-cloud" width="${size}" height="${size}" viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M 13.73 12.60 A 8.60 8.60 0 0 1 28.74 9.41 A 8.60 8.60 0 0 1 39.01 20.81 A 8.60 8.60 0 0 1 34.27 35.40 A 8.60 8.60 0 0 1 19.26 38.59 A 8.60 8.60 0 0 1 8.99 27.19 A 8.60 8.60 0 0 1 13.73 12.60 Z"/>
      <path d="M 16.8 19.5 L 20.6 23.5 L 16.8 27.5" stroke-width="2.2"/>
      <path d="M 23.8 28.2 L 30.2 28.2" stroke-width="2.2"/>
    </svg>`,

  /** Native Antigravity 4-point gradient spark (plugin brand mark) */
  sparkColor: (size = 15) =>
    `<svg class="ag-ico" width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="agSparkG" x1="2" y1="2" x2="14" y2="14" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stop-color="#4285f4"/>
          <stop offset="50%" stop-color="#34a853"/>
          <stop offset="100%" stop-color="#fbbc04"/>
        </linearGradient>
      </defs>
      <path d="M8 1.5C8.35 5.1 10.9 7.65 14.5 8C10.9 8.35 8.35 10.9 8 14.5C7.65 10.9 5.1 8.35 1.5 8C5.1 7.65 7.65 5.1 8 1.5Z" fill="url(#agSparkG)"/>
    </svg>`,

  /** Native circular progress ring (r=6, stroke 2, rotated -90deg) */
  progressRing: (ratio: number, size = 14) => {
    const r = 6;
    const circ = 2 * Math.PI * r;
    const clamped = Math.max(0, Math.min(1, Number.isFinite(ratio) ? ratio : 0));
    const offset = (circ * (1 - clamped)).toFixed(2);
    return `<svg class="ag-ico ag-ring" width="${size}" height="${size}" viewBox="0 0 16 16" fill="none" aria-hidden="true" style="transform: rotate(-90deg)">
      <circle cx="8" cy="8" r="${r}" stroke="currentColor" stroke-width="2" opacity="0.25"/>
      <circle cx="8" cy="8" r="${r}" stroke="currentColor" stroke-width="2" stroke-linecap="round"
        stroke-dasharray="${circ.toFixed(2)}" stroke-dashoffset="${offset}"/>
    </svg>`;
  },
  plus: (size = 14) => MS(`<path d="${P.add}"/>`, size),
  sendRight: (size = 14) => MS(`<path d="${P.arrow_forward}"/>`, size),
  copy: (size = 14) => MS(`<path d="${P.content_copy}"/>`, size),
  chevronLeft: (size = 14) => MS(`<path d="${P.chevron_left}"/>`, size),
  chevronRight: (size = 14) => MS(`<path d="${P.chevron_right}"/>`, size),
  chevronDown: (size = 14) => MS(`<path d="${P.expand_more}"/>`, size),
  attachFile: (size = 15) => MS(`<path d="${P.attach_file}"/>`, size),
  mentions: (size = 15) => MS(`<path d="${P.alternate_email}"/>`, size),
  actionsSlash: (size = 15) =>
    `<svg class="ag-ico" width="${size}" height="${size}" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.55" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="3" y="3" width="14" height="14" rx="3"/>
      <line x1="12.2" y1="6.4" x2="7.8" y2="13.6"/>
    </svg>`,
  browser: (size = 15) =>
    `<svg class="ag-ico" width="${size}" height="${size}" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <circle cx="10" cy="10" r="7.5"/>
      <circle cx="10" cy="10" r="2.8"/>
      <line x1="10" y1="7.2" x2="16.8" y2="7.2"/>
      <line x1="7.6" y1="11.4" x2="4.2" y2="5.5"/>
      <line x1="12.4" y1="11.4" x2="9.0" y2="17.3"/>
    </svg>`,
  drive: (size = 15) =>
    `<svg class="ag-ico" width="${size}" height="${size}" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <path d="M7.5 3.4h5l5.1 8.8-2.4 4.1H4.8l-2.4-4.1 5.1-8.8Z"/>
      <path d="M12.5 3.4 7.3 12.2h10.3"/>
      <path d="M4.8 16.3 10 7.4"/>
    </svg>`,
  openai: (size = 15) =>
    `<svg class="ag-ico ag-ico-openai" width="${size}" height="${size}" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <path d="M22.282 9.821a5.985 5.985 0 0 0-.516-4.91 6.046 6.046 0 0 0-6.51-2.9A6.065 6.065 0 0 0 4.981 4.18a5.985 5.985 0 0 0-3.998 2.9 6.046 6.046 0 0 0 .743 7.097 5.98 5.98 0 0 0 .51 4.911 6.051 6.051 0 0 0 6.515 2.9A5.985 5.985 0 0 0 13.26 24a6.056 6.056 0 0 0 5.772-4.206 5.99 5.99 0 0 0 3.997-2.9 6.056 6.056 0 0 0-.747-7.073zM13.26 22.43a4.476 4.476 0 0 1-2.876-1.04l.141-.081 4.779-2.758a.795.795 0 0 0 .392-.681v-6.737l2.02 1.168a.071.071 0 0 1 .038.052v5.583a4.504 4.504 0 0 1-4.494 4.494zM3.6 18.304a4.47 4.47 0 0 1-.535-3.014l.142.085 4.783 2.759a.771.771 0 0 0 .78 0l5.843-3.369v2.332a.08.08 0 0 1-.033.062L9.74 19.95a4.5 4.5 0 0 1-6.14-1.646zM2.34 7.896a4.485 4.485 0 0 1 2.366-1.973V11.6a.766.766 0 0 0 .388.676l5.815 3.355-2.02 1.168a.076.076 0 0 1-.071 0l-4.83-2.786A4.504 4.504 0 0 1 2.34 7.872zm16.597 3.855-5.833-3.387L15.119 7.2a.076.076 0 0 1 .071 0l4.83 2.791a4.494 4.494 0 0 1-.676 8.105v-5.678a.79.79 0 0 0-.407-.667zm2.01-3.023-.141-.085-4.774-2.782a.776.776 0 0 0-.785 0L9.409 9.23V6.897a.066.066 0 0 1 .028-.061l4.83-2.787a4.5 4.5 0 0 1 6.68 4.66zm-12.64 4.135-2.02-1.164a.08.08 0 0 1-.038-.057V6.075a4.5 4.5 0 0 1 7.375-3.453l-.142.08L8.704 5.46a.795.795 0 0 0-.393.681zm1.097-2.365 2.602-1.5 2.607 1.5v2.999l-2.597 1.5-2.607-1.5Z"/>
    </svg>`,
  modelOther: (size = 15) =>
    `<svg class="ag-ico ag-ico-other" width="${size}" height="${size}" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <polygon points="10,2.4 16.8,6.2 16.8,13.8 10,17.6 3.2,13.8 3.2,6.2"/>
      <circle cx="10" cy="10" r="2.2" fill="currentColor" stroke="none"/>
    </svg>`,
  speed: (size = 15) => MS(`<path d="${P.speed}"/>`, size),
  visibility: (size = 16) => MS(`<path d="${P.visibility}"/>`, size),
  lock: (size = 16) => MS(`<path d="${P.lock}"/>`, size),
  arrowDown: (size = 14) => MS(`<path d="${P.arrow_downward}"/>`, size),
  spinner: (size = 14) => MS(`<path d="${P.progress_activity}"/>`, size),
  check: (size = 14) => MS(`<path d="${P.check}"/>`, size),
  close: (size = 14) => MS(`<path d="${P.close}"/>`, size),
  checkCircleMono: (size = 14) => MS(`<path d="${P.check_circle}"/>`, size),
  checkCircle: (size = 14) => MS(`<path d="${P.check_circle}"/>`, size),
  xCircle: (size = 14) => MS(`<path d="${P.cancel}"/>`, size),
  alert: (size = 14) => MS(`<path d="${P.warning}"/>`, size),
  sparkle: (size = 14) => MS(`<path d="${P.auto_awesome}"/>`, size),
  terminal: (size = 14) => MS(`<path d="${P.terminal}"/>`, size),
  file: (size = 14) => MS(`<path d="${P.draft}"/>`, size),
  fileDiff: (size = 14) => MS(`<path d="${P.difference}"/>`, size),
  folder: (size = 14) => MS(`<path d="${P.folder}"/>`, size),
  search: (size = 14) => MS(`<path d="${P.search}"/>`, size),
  globe: (size = 14) => MS(`<path d="${P.language}"/>`, size),
  wrench: (size = 14) => MS(`<path d="${P.build}"/>`, size),
  list: (size = 14) => MS(`<path d="${P.list}"/>`, size),
  stop: (size = 14) => MS(`<path d="${P.stop}"/>`, size),
  external: (size = 14) => MS(`<path d="${P.open_in_new}"/>`, size),
  chart: (size = 14) => MS(`<path d="${P.monitoring}"/>`, size),
  sidebar: (size = 14) => MS(`<path d="${P.side_navigation}"/>`, size),
  compass: (size = 14) => MS(`<path d="${P.explore}"/>`, size),
  info: (size = 14) => MS(`<path d="${P.info}"/>`, size),
  shield: (size = 14) => MS(`<path d="${P.shield}"/>`, size),
  layers: (size = 14) => MS(`<path d="${P.layers}"/>`, size),
  subagent: (size = 14) => MS(`<path d="${P.smart_toy}"/>`, size),
  permissions: (size = 14) => MS(`<path d="${P.permissions}"/>`, size),
};

/**
 * Return exact native Antigravity color-coded mini file-type icon for a path/filename
 * (matching Screenshot 5 & 6: blue TS, blue {}, blue M↓, Python snake, gray file).
 */
export function fileTypeIcon(pathStr: string): string {
  const lower = (pathStr || "").toLowerCase().trim();
  if (/\.(ts|tsx)$/.test(lower)) {
    return `<span class="ag-ft ag-ft-ts">TS</span>`;
  }
  if (/\.(js|jsx|mjs|cjs)$/.test(lower)) {
    return `<span class="ag-ft ag-ft-js">JS</span>`;
  }
  if (/\.(css|scss|less)$/.test(lower)) {
    return `<span class="ag-ft ag-ft-css">{ }</span>`;
  }
  if (/\.(md|mdx|markdown)$/.test(lower)) {
    return `<span class="ag-ft ag-ft-md">M↓</span>`;
  }
  if (/\.py$/.test(lower)) {
    return `<span class="ag-ft ag-ft-py">Py</span>`;
  }
  if (/\.(json|jsonc|jsonl)$/.test(lower)) {
    return `<span class="ag-ft ag-ft-json">{ }</span>`;
  }
  if (/\.(html|htm|svg|xml)$/.test(lower)) {
    return `<span class="ag-ft ag-ft-html">&lt;&gt;</span>`;
  }
  if (/\.(sh|bash|ps1|bat|cmd)$/.test(lower)) {
    return `<span class="ag-ft ag-ft-sh">&gt;_</span>`;
  }
  if (/\.(rs|go|java|c|cpp|h)$/.test(lower)) {
    const ext = lower.split(".").pop()?.toUpperCase().slice(0, 2) || "C";
    return `<span class="ag-ft ag-ft-ts">${ext}</span>`;
  }
  return `<span class="ag-ft-doc">${icons.file(13)}</span>`;
}
