using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class Leaderboard
    {
        public string Winner(string[] names, int[] scores)
        {
            string winner = null;
            int best = int.MinValue;
            for (int i = 0; i < names.Length; i++)
            {
                if (scores[i] >= best)
                {
                    best = scores[i];
                    winner = names[i];
                }
            }
            return winner;
        }
    }
}
