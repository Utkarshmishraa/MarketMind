import NewsBoard from '@/components/news/NewsBoard';
import {routeMetadata} from '@/components/shell/nav';
import InsightsView from '@/components/mood/InsightsView';
import DrishtiView from '@/components/news/DrishtiView';
import own from '@/components/news/News.module.css';

export async function generateMetadata({searchParams}) {
  return routeMetadata('/news', new URLSearchParams((await searchParams) || {}).toString());
}
// Owner 12 Dec 2026 ("multiple tabs inside news make no sense: put them all in one page"): India stories, the Drishti labels,
// the market mood (Insights, T-3747) and World stories in sections of one page, with a jump bar. The old ?tab= addresses
// open the same page. T-2448: ?tab=knowledge lands on /ai. T-2507: ?symbol= one symbol (the India board).
const SECTIONS = [['india', 'India'], ['drishti', 'Drishti'], ['insights', 'Insights'], ['world', 'World']];

export default async function NewsPage({searchParams}) {
  const params = (await searchParams) || {};
  const symbol = typeof params.symbol === 'string' ? params.symbol : '';
  return (
    <main className={own.sections} data-page="news">
      <h1 className="ui-sr">News</h1>
      <nav className={own.jump} aria-label="News sections">
        {SECTIONS.map(([id, label]) => <a key={id} href={`#news-${id}`} className="ui-chip">{label}</a>)}
      </nav>
      <section id="news-india" aria-label="News · India"><NewsBoard tab="india" symbol={symbol} embedded /></section>
      <section id="news-drishti" aria-label="News · Drishti"><DrishtiView /></section>
      <section id="news-insights" aria-label="News · Insights"><InsightsView /></section>
      <section id="news-world" aria-label="News · World"><NewsBoard tab="world" embedded /></section>
    </main>
  );
}
