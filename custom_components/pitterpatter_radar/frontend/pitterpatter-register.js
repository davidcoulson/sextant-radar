// PitterPatter's panel takes add-ons' registrations from globalThis.pitterpatterAddons; one with a built-in's id replaces it.
export function register(kind, registration) {
  const slots = (globalThis.pitterpatterAddons ||= { interface: 1, pictures: [] });
  const list = (slots[kind] ||= []);
  const i = list.findIndex((r) => r.id === registration.id);
  if (i < 0) list.push(registration); else list[i] = registration;
  window.dispatchEvent(new Event("pitterpatter-addons"));
}
