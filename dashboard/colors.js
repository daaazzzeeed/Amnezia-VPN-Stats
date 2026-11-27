export const hostColors = ["#9b84fa", "#ee83ba", "#5eadef", "#8298b5"];
export const downloadColor = "#86baff";
export const uploadColor = "#79dbbf";
export const trendColor = "#f2f5ff";
export const neutralColor = "#a1adc4";

const clientPalette = [
  "#9b84fa", "#ee83ba", "#62b8ff", "#62d9b0", "#ffbf75", "#eb7e74",
  "#6cd8e8", "#bdcb77", "#ab9fdc", "#f5986e", "#76a68a", "#d4a1c6",
];

export function clientColors(clients, additionalIds = []) {
  const ids = [...new Set([...clients.map((client) => client.id), ...additionalIds])].sort();
  return new Map(ids.map((id, index) => {
    const color = clientPalette[index] ?? `hsl(${index * 137.508 % 360} 72% 67%)`;
    return [id, color];
  }));
}
