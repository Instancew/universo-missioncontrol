import { useRover } from '../../context/RoverContext';
import { JETSONS } from '../../services/cameras';

export default function JetsonSelector() {
  const { jetson, selectJetson } = useRover();

  return (
    <select
      aria-label="Camera source"
      className="rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200"
      value={jetson.id}
      title={jetson.ip}
      onChange={event => selectJetson(JETSONS.find(source => source.id === event.target.value))}
    >
      {JETSONS.map(source => <option key={source.id} value={source.id}>{source.name}</option>)}
    </select>
  );
}
