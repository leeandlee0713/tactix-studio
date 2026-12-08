import { parseStartFromUrl, parseYouTubeId } from '../engine/youtubeCapture';

describe('YouTube link parsing', () => {
  it('finds the video id in every common link form', () => {
    expect(parseYouTubeId('https://youtu.be/dQw4w9WgXcQ?t=42')).toBe('dQw4w9WgXcQ');
    expect(parseYouTubeId('https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=x')).toBe('dQw4w9WgXcQ');
    expect(parseYouTubeId('https://m.youtube.com/watch?v=dQw4w9WgXcQ')).toBe('dQw4w9WgXcQ');
    expect(parseYouTubeId('https://www.youtube.com/shorts/dQw4w9WgXcQ')).toBe('dQw4w9WgXcQ');
    expect(parseYouTubeId('https://www.youtube.com/live/dQw4w9WgXcQ?si=a')).toBe('dQw4w9WgXcQ');
    expect(parseYouTubeId('https://www.youtube.com/embed/dQw4w9WgXcQ')).toBe('dQw4w9WgXcQ');
    expect(parseYouTubeId('dQw4w9WgXcQ')).toBe('dQw4w9WgXcQ');
    expect(parseYouTubeId('https://example.com/watch?v=dQw4w9WgXcQ')).toBeNull();
  });

  it('reads a start time from the link', () => {
    expect(parseStartFromUrl('https://youtu.be/dQw4w9WgXcQ?t=90')).toBe(90);
    expect(parseStartFromUrl('https://youtu.be/dQw4w9WgXcQ?t=1m30s')).toBe(90);
    expect(parseStartFromUrl('https://youtu.be/dQw4w9WgXcQ')).toBeNull();
  });
});
