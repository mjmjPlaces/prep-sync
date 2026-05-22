const navItems = ["홈", "식단", "카트"] as const;

export default function BottomNav() {
  return (
    <nav
      className="sticky bottom-0 border-t border-gray-200 bg-white"
      aria-label="하단 네비게이션"
    >
      <ul className="flex items-center justify-around py-3">
        {navItems.map((label) => (
          <li key={label}>
            <button
              type="button"
              className="px-4 py-2 text-sm font-medium text-gray-600"
              aria-label={label}
            >
              {label}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
