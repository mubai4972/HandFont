"""用简单笔画构成全角标点，使个人字体的构建不依赖系统安装的中文字库。"""
from __future__ import annotations
import numpy as np


def punctuation(ch):
    def dot(x,y):
        t = np.arange(0, 9) * np.pi / 4
        return np.column_stack([x+.013*np.cos(t),y+.015*np.sin(t)])
    def quote(x,y):
        return np.array([[x+.005,y+.01],[x-.028,y],[x,y+.03],[x+.01,y-.024],[x-.01,y-.08],[x-.054,y-.115]])
    def line(*p):
        return np.array(p,float)
    if ch in '「」':
        q=[line((.70,.77),(.34,.77),(.334,.19))]
        if ch=='」': q=[np.array([1,.74])-s for s in q]
    elif ch in '（）《》【】':
        if ch in '（）':
            q=[line((.608,.805),(.504,.695),(.416,.532),(.377,.37),(.386,.218),(.435,.082),(.548,-.054))]
        elif ch in '《》':
            q=[line((x,.733),(x-.166,.397),(x-.028,.045)) for x in (.474,.662)]
        else:
            q=[line((.624,.76),(.365,.76),(.35,.002),(.596,.006)),line((.377,.72),(.403,.36),(.353,.037))]
        if ch in '）》】':q=[np.array([1,0])+s*[-1,1] for s in q]
    elif ch in '‘’“”':
        q=[quote(x,.694) for x in ((.362,.547) if ch in '“”' else (.45,))]
        if ch in '‘“':q=[np.array([.94,1.313])-s for s in q]
    elif ch=='？':
        q=[line((.274,.534),(.30,.626),(.392,.689),(.51,.694),(.61,.652),(.639,.579),(.611,.482),
                (.523,.403),(.453,.317),(.44,.232)),dot(.426,.093)]
    elif ch=='！':
        q=[line((.49,.72),(.483,.51),(.46,.246)),dot(.446,.091)]
    elif ch=='—':q=[line((.048,.376),(.506,.386),(.963,.38))]
    elif ch=='…':q=[dot(x,.368) for x in (.218,.498,.778)]
    elif ch=='～':q=[line((.14,.33),(.255,.414),(.367,.425),(.563,.345),(.671,.32),(.798,.387),(.851,.433))]
    elif ch in '；，：、':
        q=[dot(.245,.487)] if ch in '；：' else []
        q+=[dot(.239,.128)] if ch=='：' else ([line((.18,.184),(.286,.066))] if ch=='、' else [quote(.242,.123)])
    elif ch=='。':
        t=np.arange(0,17)*np.pi/8
        q=[np.column_stack([.251+.066*np.cos(t),.115+.068*np.sin(t)])]
    else:
        return None
    return q,dict(source='handfont:punctuation',script='cjk',advance=1.,width=.04)

