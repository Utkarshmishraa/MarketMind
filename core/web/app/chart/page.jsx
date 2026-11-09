'use client';

// The Charts page always shows the chart, so its code loads with the page (the stock pop-up loads none of it).
import ChartsPage from '@/components/chart/ChartsPage';

export default function ChartRoute() {
  return <ChartsPage />;
}
