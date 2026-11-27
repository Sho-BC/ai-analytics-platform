// Side legends sit beside the chart; top/bottom stack around it.
export default function WithLegend({ position, legend, children }) {
  if (!legend || !position || position === "none") return children;
  if (position === "left" || position === "right") {
    return (
      <div className={`legend-side legend-side-${position}`}>
        {position === "left" && legend}
        <div className="legend-side-main">{children}</div>
        {position === "right" && legend}
      </div>
    );
  }
  return <>{position === "top" && legend}{children}{position === "bottom" && legend}</>;
}
