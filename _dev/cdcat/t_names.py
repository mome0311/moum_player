import sys; sys.path.insert(0,"src")
from moum_player.library import lookup_names as n
for s in ["Random Access Memories - 10th Anniversary Edition","Clarity Deluxe Edition","Album [Disc 1]","アルバム 初回限定盤B","Ｔｒｕｅ （Limited Edition）","X [ABCD-1234]","Disc 1","Actual Life 3 (January 1 - September 9 2022)","1992-2002","Brat (Deluxe)","ONE!","Stay+","Back to the Future, Part: Original Motion Picture Soundtrack"]:
    print(repr(s),"->",n.name_variants(s))
for a in ["V.A.","Various Artists","Skrillex feat. Sirah","モモタロス ウラタロス キンタロス リュウタロス（CV.関 俊彦）","Daft Punk","Earth, Wind & Fire","","オムニバス"]:
    print(a,"->",n.artist_variants(a))
print(n.loose_words("Back to the Future, Part: Original Motion Picture Soundtrack"))
