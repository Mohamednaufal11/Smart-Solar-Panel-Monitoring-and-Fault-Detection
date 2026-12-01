const number = (value, digits = 3) => value == null || value === '' ? '—' : Number(value).toLocaleString(undefined, { maximumFractionDigits: digits })

export function DataTable({ rows = [], columns = [], onRowClick, label = 'Data table', rowKey = 'panel_id', empty = 'No rows match this filter.' }) {
  return <div className="table-scroll"><table className="data-table" aria-label={label}>
    <thead><tr>{columns.map(column => <th scope="col" key={column.key}>{column.label}</th>)}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={row[rowKey] ?? index} onClick={onRowClick ? () => onRowClick(row) : undefined} className={onRowClick ? 'clickable-row' : ''} tabIndex={onRowClick ? 0 : undefined} onKeyDown={onRowClick ? event => event.key === 'Enter' && onRowClick(row) : undefined}>
      {columns.map(column => <td key={column.key}>{column.render ? column.render(row[column.key], row) : column.number ? number(row[column.key], column.digits ?? 3) : (row[column.key] ?? '—')}</td>)}
    </tr>)}</tbody>
  </table>{rows.length === 0 && <div className="table-empty">{empty}</div>}</div>
}

export const LIVE_PANEL_COLUMNS = [
  { key: 'panel_id', label: 'panel_id' }, { key: 'power_w', label: 'power_w', number: true },
  { key: 'voltage', label: 'voltage', number: true }, { key: 'current', label: 'current', number: true },
  { key: 'irradiance', label: 'irradiance', number: true }, { key: 'panel_temp', label: 'panel_temp', number: true },
  { key: 'efficiency_pct', label: 'efficiency_pct', number: true }, { key: 'ambient_temp', label: 'ambient_temp', number: true },
  { key: 'humidity', label: 'humidity', number: true }, { key: 'wind_speed', label: 'wind_speed', number: true },
  { key: 'inverter_efficiency', label: 'inverter_efficiency', number: true }, { key: 'grid_status', label: 'grid_status' },
  { key: 'condition', label: 'condition', render: value => <span className={`status-pill ${String(value).toLowerCase()}`}>{value}</span> },
]
