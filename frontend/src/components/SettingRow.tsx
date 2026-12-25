export function SettingRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="setting-row">
      <span>{label}</span>
      <strong title={value}>{value}</strong>
    </div>
  )
}
